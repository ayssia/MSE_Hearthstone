"""Unity 6 mesh decoder.

背景：客户端 Unity 6000.3 的网格把顶点缓冲外置到 bundle 里的 `.resS`，
`m_VertexData.m_DataSize` 恒为空，UnityPy 自带的 mesh 解析因此返回 0 顶点。
真正的位置在顶层的 `m_StreamData = {offset, size, path}`。

另外 `m_Channels` 里偶发 dimension 被读成 52 这种非法值（解析偏移一位导致），
所以这里不信任 dimension，改用「下一个通道的 offset 间距 ÷ 格式字节数」反推维度，
每个通道的字节跨度是自洽的（sum = stride）。
"""
import os
import re

import numpy as np
import UnityPy

# UnityEngine.Rendering.VertexAttributeFormat
FMT = {
    0: ("f", 4),   # Float32
    1: ("e", 2),   # Float16
    2: ("B", 1),   # UNorm8
    3: ("b", 1),   # SNorm8
    4: ("H", 2),   # UNorm16
    5: ("h", 2),   # SNorm16
    6: ("B", 1),   # UInt8
    7: ("b", 1),   # SInt8
    8: ("H", 2),   # UInt16
    9: ("h", 2),   # SInt16
    10: ("I", 4),  # UInt32
    11: ("i", 4),  # SInt32
}
NORMED = {2: 255.0, 3: 127.0, 4: 65535.0, 5: 32767.0}


class BundleCache:
    """按需读取 bundle 内的 .resS，并按 cab 名缓存解码后的字节。"""

    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.cab_map = None
        self._ress = {}
        self._env = {}

    def load_cab_map(self):
        if self.cab_map is not None:
            return self.cab_map
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cab_map.json")
        import json
        self.cab_map = json.load(open(path, encoding="utf-8"))
        return self.cab_map

    def res_bytes(self, stream_data, assets_file, bundle_path):
        """把 m_StreamData 解析成字节。

        必须按 streamData.path 里的 CAB 名找**对应的那个包**：用当前 bundle 的
        .resS 去切同一组 offset/size 会在长度刚好够时切出错位数据，静默出错的代价
        太大（错位几何画出来就是错的卡），所以换包时一律先校验 CAB 归属。
        """
        size = int(stream_data.get("size") or 0)
        offset = int(stream_data.get("offset") or 0)
        if not size:
            return b""

        m = re.search(r"(CAB-[0-9a-f]{32})", stream_data.get("path") or "", re.I)
        cab = m.group(1).lower() if m else None

        tried = []
        if cab:
            fname = self.load_cab_map().get(cab)
            if fname:
                tried.append(fname)
        if bundle_path:
            tried.append(os.path.basename(bundle_path))

        for fname in tried:
            blob, owned = self._blob(fname)
            if cab and owned and cab not in owned:
                continue
            if blob and len(blob) >= offset + size:
                return blob[offset:offset + size]

        raise RuntimeError("resS 里取不到顶点数据 offset=%d size=%d cab=%s bundle=%s"
                           % (offset, size, cab, os.path.basename(bundle_path or "")))

    def _blob(self, bundle_filename):
        """返回 (resS 字节, 该包内的 CAB 名集合)。"""
        if bundle_filename in self._ress:
            return self._ress[bundle_filename]
        path = bundle_filename if os.path.isabs(bundle_filename) else os.path.join(self.data_dir, bundle_filename)
        blob, owned = self._read_ress(path)
        self._ress[bundle_filename] = (blob, owned)
        return blob, owned

    @staticmethod
    def _read_ress(bundle_path):
        """取 bundle 内 .resS 的原始字节，同时返回该包内的 CAB 名集合。

        注意：UnityPy 里 .resS 条目不一定挂在 SerializedFile 下，常见是它本身
        就是一个 EndianBinaryReader_Memoryview，直接拿 .bytes 即可。
        """
        try:
            bf = UnityPy.load(bundle_path).file
        except Exception:
            return b"", set()
        items = getattr(bf, "files", None) or {}
        owned = {str(k).lower() for k in items.keys()}
        for name, sf in items.items():
            if not str(name).lower().endswith(".ress"):
                continue
            blob = getattr(sf, "bytes", None)
            if blob is not None:
                return bytes(blob), owned
            r = getattr(sf, "reader", None) or sf
            if hasattr(r, "read_bytes") and hasattr(r, "Length"):
                r.Position = 0
                return r.read_bytes(r.Length), owned
        return b"", owned


def _channel_spans(channels, stride):
    """返回 [(channel_index, offset, fmt, size, dim)]，dim 由 offset 间距反推。"""
    live = []
    for i, c in enumerate(channels):
        dim = c.get("dimension") or 0
        if dim <= 0:
            continue
        off = c.get("offset") or 0
        live.append([i, off, c.get("format"), c.get("dimension"), c.get("stream")])
    # 只保留同一个 stream（多流场景少见，这里取 stream 0 的主通道）
    if not live:
        return []
    stream0 = min(x[4] for x in live)
    live = [x for x in live if x[4] == stream0]
    live.sort(key=lambda x: x[1])

    out = []
    for k, (idx, off, fmt, dim, _stream) in enumerate(live):
        nxt = live[k + 1][1] if k + 1 < len(live) else stride
        span = nxt - off
        size = FMT.get(fmt, ("f", 4))[1]
        if span <= 0 or size <= 0:
            continue
        inferred = span // size
        real_dim = dim if 1 <= dim <= 4 and dim == inferred else inferred
        if real_dim <= 0:
            continue
        out.append((idx, off, fmt, size, real_dim))
    return out


NPDT = {
    0: "<f4", 1: "<f2", 2: "u1", 3: "i1", 4: "<u2", 5: "<i2",
    6: "u1", 7: "i1", 8: "<u2", 9: "<i2", 10: "<u4", 11: "<i4",
}


def _read_attr(data, n, stride, off, fmt, size, dim):
    """按 stride 视图一次取完该通道，比逐顶点 unpack 快得多。"""
    base = NPDT.get(fmt, "<f4")
    dt = np.dtype({"names": ["v"], "formats": [(base, dim)],
                   "offsets": [off], "itemsize": stride})
    buf = data[: n * stride]
    if len(buf) < n * stride:
        buf = buf + b"\x00" * (n * stride - len(buf))
    arr = np.frombuffer(buf, dtype=dt, count=n)["v"]
    val = np.nan_to_num(np.asarray(arr, np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    if fmt in NORMED:
        val = val / np.float32(NORMED[fmt])
    if fmt in (3, 5):
        val = np.clip(val, -1.0, 1.0)
    return val.reshape(n, dim)


def _get(obj, name, default=None):
    """兼容 typetree 的 dict 与 UnityPy 的强类型对象两种形态。"""
    if obj is None:
        return default
    if isinstance(obj, dict):
        v = obj.get(name, default)
    else:
        v = getattr(obj, name, default)
    return default if v is None else v


def decode_parts(vertex_count, channels, data, index_buffer, index_format, submeshes):
    """由拆好的原始字段解码出 pos / uv / submesh 索引。

    channels: channel 对象或 dict 列表（stream/offset/format/dimension）
    data:     顶点缓冲字节
    """
    n = int(vertex_count or 0)
    if n <= 0 or not data:
        return None
    stride = len(data) // n
    if stride <= 0:
        return None

    chans = []
    for c in (channels or []):
        chans.append({
            "stream": int(_get(c, "stream", 0)),
            "offset": int(_get(c, "offset", 0)),
            "format": int(_get(c, "format", 0)),
            "dimension": int(_get(c, "dimension", 0)),
        })

    spans = _channel_spans(chans, stride)
    by_index = {c[0]: c for c in spans}

    def attr(ci, want_dim):
        c = by_index.get(ci)
        if c is None:
            return np.zeros((n, want_dim), np.float32)
        _i, off, fmt, size, dim = c
        return _read_attr(data, n, stride, off, fmt, size, dim)[:, :want_dim]

    pos = attr(0, 3)
    uv = attr(4, 2)
    cols = attr(3, 4) if 3 in by_index else None

    # firstByte 是「按原始索引宽度计的字节偏移」，必须用 m_IndexFormat 决定，
    # 不能用 numpy 推断出来的 dtype。
    isize = 2 if int(index_format or 0) == 0 else 4
    want = sum(int(_get(s, "indexCount", 0) or 0) for s in (submeshes or []))

    if isinstance(index_buffer, (bytes, bytearray)):
        raw = bytes(index_buffer)
        idxs = np.frombuffer(raw, dtype=np.uint16 if isize == 2 else np.uint32)
    else:
        seq = np.asarray(index_buffer if index_buffer is not None else [], dtype=np.uint32)
        # UnityPy 的强类型对象把 m_IndexBuffer 给成「逐字节的 int 列表」，
        # 直接当索引用会把每个字节变成一个顶点号，三角形彻底错位。
        # 用 submesh 的 indexCount 之和判定：字节数 = 索引数 × 宽度。
        if want and len(seq) == want * isize:
            idxs = np.frombuffer(seq.astype(np.uint8).tobytes(),
                                 dtype=np.uint16 if isize == 2 else np.uint32)
        else:
            idxs = seq.astype(np.uint16 if isize == 2 else np.uint32)

    subs = []
    for s in (submeshes or []):
        fb = int(_get(s, "firstByte", 0))
        ic = int(_get(s, "indexCount", 0))
        if ic <= 0:
            continue
        start = fb // isize
        part = idxs[start:start + ic]
        if len(part) >= 3:
            subs.append(part.astype(np.int64))
    if not subs and len(idxs) >= 3:
        subs.append(idxs.astype(np.int64))

    return {"pos": pos, "uv": uv, "cols": cols, "subs": subs, "stride": stride}


def decode_mesh_object(mesh, cache, bundle_path):
    """mesh: 已 read() 的 UnityPy Mesh 对象（强类型）。不需要 typetree。"""
    vd = getattr(mesh, "m_VertexData", None)
    if vd is None:
        return None
    data = getattr(vd, "m_DataSize", None) or b""
    if not data:
        sd = getattr(mesh, "m_StreamData", None)
        if sd is not None:
            try:
                data = cache.res_bytes(_as_sd(sd), None, bundle_path)
            except Exception:
                data = b""
    return decode_parts(
        getattr(vd, "m_VertexCount", 0),
        getattr(vd, "m_Channels", None),
        data,
        getattr(mesh, "m_IndexBuffer", None),
        getattr(mesh, "m_IndexFormat", 0),
        getattr(mesh, "m_SubMeshes", None),
    )


def _as_sd(sd):
    return {"offset": int(_get(sd, "offset", 0)),
            "size": int(_get(sd, "size", 0)),
            "path": _get(sd, "path", "") or ""}


def decode_mesh(mesh_obj, cache, bundle_path):
    """mesh_obj: UnityPy ObjectReader（type == Mesh）。走 typetree，字段最可靠。"""
    try:
        tt = mesh_obj.read_typetree()
    except Exception:
        return None
    if not tt:
        return None

    vd = tt.get("m_VertexData") or {}
    data = vd.get("m_DataSize") or b""
    if not data:
        try:
            data = cache.res_bytes(tt.get("m_StreamData") or {}, None, bundle_path)
        except Exception:
            data = b""
    return decode_parts(
        vd.get("m_VertexCount"),
        vd.get("m_Channels"),
        data,
        tt.get("m_IndexBuffer"),
        tt.get("m_IndexFormat"),
        tt.get("m_SubMeshes"),
    )
