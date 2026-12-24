using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using BepInEx;
using UnityEngine;

namespace HSMeshDump
{
    /// <summary>
    /// 导出卡牌 actor 在运行时的完整几何真值。
    ///
    /// 为什么需要它：
    ///   1. 客户端 bundle 里宝石/缎带等网格的顶点数据是外置/量化存储，UnityPy 1.25.4
    ///      读不出来（m_DataSize 恒为 0，m_Channels 解析出 dimension=52 这种非法值）。
    ///   2. 这些物件带 Animation，prefab 保存的静止姿态未必等于实际显示姿态。
    /// 运行时 Mesh 已完全展开，这里把 vertices / uv / triangles 连同 world matrix
    /// 与材质状态一起落盘，作为后续栅格化的唯一真值来源。
    ///
    /// 用法：进游戏 -> 收藏里打开一张卡 -> 按 F9。输出到 OUT_DIR。
    ///      F10 = 额外把贴图导成 PNG。
    /// </summary>
    [BepInPlugin("mse.hs.meshdump", "HS Mesh Dump", "2.0")]
    public class MeshDumpPlugin : BaseUnityPlugin
    {
        private const string OUT_DIR = @"D:\tools\trae_projects\MSE_Hearthstone\runtime_dump";

        private int _dumps;
        private float _lastScan;
        private readonly HashSet<int> _seenRoots = new HashSet<int>();

        private void Awake()
        {
            Logger.LogInfo("HSMeshDump v2 ready — 打开一张卡后按 F9 导出几何，F10 连贴图一起导");
        }

        private void Update()
        {
            try
            {
                if (Input.GetKeyDown(KeyCode.F9)) { Dump("manual", false); return; }
                if (Input.GetKeyDown(KeyCode.F10)) { Dump("manual+tex", true); return; }

                if (Time.unscaledTime - _lastScan < 2f) return;
                _lastScan = Time.unscaledTime;
                if (_dumps >= 4) return;

                Transform root = FindCardRoot();
                if (root == null) return;
                if (_seenRoots.Contains(root.GetInstanceID())) return;
                _seenRoots.Add(root.GetInstanceID());
                Dump("auto:" + root.name, false);
            }
            catch (Exception e)
            {
                Logger.LogError("mesh dump failed: " + e);
            }
        }

        /// <summary>找场景里 Renderer 最多的 Card_* 节点（即当前正在显示的那张卡）。</summary>
        private static Transform FindCardRoot()
        {
            Transform best = null;
            int bestCount = 0;
            foreach (var t in Resources.FindObjectsOfTypeAll<Transform>())
            {
                if (t == null || !t.gameObject.scene.IsValid()) continue;
                if (!t.name.StartsWith("Card_")) continue;
                if (!t.gameObject.activeInHierarchy) continue;
                int n = t.GetComponentsInChildren<Renderer>(true).Length;
                if (n > bestCount) { bestCount = n; best = t; }
            }
            return bestCount >= 8 ? best : null;
        }

        private void Dump(string tag, bool withTextures)
        {
            Transform root = null;
            foreach (var t in Resources.FindObjectsOfTypeAll<Transform>())
            {
                if (t == null || !t.gameObject.scene.IsValid()) continue;
                if (!t.name.StartsWith("Card_")) continue;
                if (!t.gameObject.activeInHierarchy) continue;
                int n = t.GetComponentsInChildren<Renderer>(true).Length;
                if (root == null || n > root.GetComponentsInChildren<Renderer>(true).Length) root = t;
            }
            if (root == null) { Logger.LogWarning("没找到 Card_* 根节点，先打开一张卡再按 F9"); return; }

            string stamp = DateTime.Now.ToString("yyyyMMdd-HHmmss") + "-" + (_dumps + 1);
            string dir = Path.Combine(OUT_DIR, stamp);
            Directory.CreateDirectory(dir);
            string geoDir = Path.Combine(dir, "geo");
            Directory.CreateDirectory(geoDir);
            string texDir = Path.Combine(dir, "tex");
            if (withTextures) Directory.CreateDirectory(texDir);

            var meshes = new List<string>();
            var textMeshes = new List<string>();
            var texSeen = new HashSet<string>();
            int gi = 0;

            foreach (var mf in root.GetComponentsInChildren<MeshFilter>(true))
            {
                if (mf == null) continue;
                var mesh = mf.sharedMesh;
                if (mesh == null || mesh.vertexCount == 0) continue;

                var go = mf.gameObject;
                var mr = go.GetComponent<MeshRenderer>();
                var t = mf.transform;
                string path = PathOf(t, root);

                string geoName = null;
                if (mesh.vertexCount <= 2000000)
                {
                    geoName = string.Format("{0:D3}_{1}.json", gi++, Sanitize(mesh.name, 60));
                    WriteGeometry(Path.Combine(geoDir, geoName), mesh, t.localToWorldMatrix);
                }

                var sb = new StringBuilder(1024);
                sb.Append('{');
                Field(sb, "path", path); sb.Append(',');
                Field(sb, "mesh", mesh.name); sb.Append(',');
                sb.Append("\"verts\":").Append(mesh.vertexCount).Append(',');
                sb.Append("\"subMeshes\":").Append(mesh.subMeshCount).Append(',');
                sb.Append("\"activeSelf\":").Append(go.activeSelf ? "true" : "false").Append(',');
                sb.Append("\"activeInHierarchy\":").Append(go.activeInHierarchy ? "true" : "false").Append(',');
                sb.Append("\"layer\":").Append(go.layer).Append(',');
                sb.Append("\"rendererEnabled\":").Append(mr != null && mr.enabled ? "true" : "false").Append(',');
                sb.Append("\"sortingOrder\":").Append(mr != null ? mr.sortingOrder : 0).Append(',');
                Field(sb, "sortingLayer", mr != null ? mr.sortingLayerName : ""); sb.Append(',');
                sb.Append("\"worldPos\":[").Append(V(t.position)).Append("],");
                sb.Append("\"worldScale\":[").Append(V(t.lossyScale)).Append("],");
                sb.Append("\"localToWorld\":[").Append(Mat(t.localToWorldMatrix)).Append("],");
                Bounds wb = new Bounds(t.TransformPoint(mesh.bounds.center),
                                       Vector3.Scale(mesh.bounds.size, Abs(t.lossyScale)));
                sb.Append("\"worldBounds\":{\"min\":[").Append(V(wb.min))
                  .Append("],\"max\":[").Append(V(wb.max)).Append("]},");
                sb.Append("\"subMeshInfo\":[");
                for (int s = 0; s < mesh.subMeshCount; s++)
                {
                    var d = mesh.GetSubMesh(s);
                    if (s > 0) sb.Append(',');
                    sb.Append("{\"topology\":\"").Append(d.topology).Append("\",\"indexStart\":")
                      .Append(d.indexStart).Append(",\"indexCount\":").Append(d.indexCount)
                      .Append(",\"baseVertex\":").Append(d.baseVertex).Append('}');
                }
                sb.Append("],\"materials\":[");
                var mats = mr != null ? mr.sharedMaterials : null;
                for (int i = 0; mats != null && i < mats.Length; i++)
                {
                    if (i > 0) sb.Append(',');
                    sb.Append(MaterialJson(mats[i], withTextures, texDir, texSeen));
                }
                sb.Append(']');
                if (geoName != null) { sb.Append(','); Field(sb, "geo", "geo/" + geoName); }
                sb.Append('}');
                meshes.Add(sb.ToString());
            }

            foreach (var tm in root.GetComponentsInChildren<TextMesh>(true))
            {
                if (tm == null) continue;
                var t = tm.transform;
                var sb = new StringBuilder(512);
                sb.Append('{');
                Field(sb, "path", PathOf(t, root)); sb.Append(',');
                Field(sb, "text", tm.text); sb.Append(',');
                Field(sb, "font", tm.font != null ? tm.font.name : ""); sb.Append(',');
                sb.Append("\"fontSize\":").Append(tm.fontSize).Append(',');
                sb.Append("\"characterSize\":").Append(N(tm.characterSize)).Append(',');
                sb.Append("\"lineSpacing\":").Append(N(tm.lineSpacing)).Append(',');
                sb.Append("\"anchor\":\"").Append(tm.anchor).Append("\",");
                sb.Append("\"alignment\":\"").Append(tm.alignment).Append("\",");
                sb.Append("\"richText\":").Append(tm.richText ? "true" : "false").Append(',');
                sb.Append("\"color\":[").Append(C(tm.color)).Append("],");
                sb.Append("\"localToWorld\":[").Append(Mat(t.localToWorldMatrix)).Append("],");
                Bounds b = tm.GetComponent<MeshRenderer>() != null
                    ? tm.GetComponent<MeshRenderer>().bounds
                    : new Bounds(t.position, Vector3.zero);
                sb.Append("\"worldBounds\":{\"min\":[").Append(V(b.min)).Append("],\"max\":[")
                  .Append(V(b.max)).Append("]}");
                var mf2 = tm.GetComponent<MeshFilter>();
                if (mf2 != null && mf2.sharedMesh != null && mf2.sharedMesh.vertexCount > 0)
                {
                    string gn = string.Format("TEXT_{0}.json", Sanitize(tm.name, 40));
                    WriteGeometry(Path.Combine(geoDir, gn), mf2.sharedMesh, t.localToWorldMatrix);
                    sb.Append(','); Field(sb, "geo", "geo/" + gn);
                }
                sb.Append('}');
                textMeshes.Add(sb.ToString());
            }

            var doc = new StringBuilder();
            doc.Append("{\n");
            doc.Append("  \"tag\": \"").Append(Esc(tag)).Append("\",\n");
            doc.Append("  \"unity\": \"").Append(Application.unityVersion).Append("\",\n");
            doc.Append("  \"screen\": [").Append(Screen.width).Append(", ").Append(Screen.height).Append("],\n");
            doc.Append("  \"root\": \"").Append(Esc(root.name)).Append("\",\n");
            doc.Append("  \"meshes\": [\n    ").Append(string.Join(",\n    ", meshes.ToArray())).Append("\n  ],\n");
            doc.Append("  \"textMeshes\": [\n    ").Append(string.Join(",\n    ", textMeshes.ToArray())).Append("\n  ]\n");
            doc.Append("}\n");
            File.WriteAllText(Path.Combine(dir, "manifest.json"), doc.ToString(), new UTF8Encoding(false));

            _dumps++;
            Logger.LogInfo(string.Format("dump #{0} -> {1}  (网格 {2}, 文本 {3}, 贴图 {4})",
                                         _dumps, dir, meshes.Count, textMeshes.Count, texSeen.Count));
        }

        private static string MaterialJson(Material mat, bool withTex, string texDir, HashSet<string> seen)
        {
            if (mat == null) return "null";
            var sb = new StringBuilder(512);
            sb.Append('{');
            Field(sb, "name", mat.name); sb.Append(',');
            Field(sb, "shader", mat.shader != null ? mat.shader.name : ""); sb.Append(',');
            sb.Append("\"renderQueue\":").Append(mat.renderQueue).Append(',');
            sb.Append("\"colors\":{");
            string[] colNames = { "_Color", "_Color2", "_SecondTint", "_Tint", "_OutlineColor", "_SpecularColor" };
            bool fc = true;
            foreach (var cn in colNames)
            {
                if (!mat.HasProperty(cn)) continue;
                if (!fc) sb.Append(',');
                fc = false;
                sb.Append('"').Append(cn).Append("\":[").Append(C(mat.GetColor(cn))).Append(']');
            }
            sb.Append("},\"floats\":{");
            string[] flNames = { "_EnableDualClass", "_MiddleValue", "_Alpha", "_Glossiness", "_LightingBlend",
                                 "_OutlineOffsetX", "_OutlineOffsetY", "_BoldOffsetX", "_BoldOffsetY" };
            bool ff = true;
            foreach (var fn in flNames)
            {
                if (!mat.HasProperty(fn)) continue;
                if (!ff) sb.Append(',');
                ff = false;
                sb.Append('"').Append(fn).Append("\":").Append(N(mat.GetFloat(fn)));
            }
            sb.Append("},\"textures\":{");
            string[] texNames = { "_MainTex", "_SecondTex", "_MaskTex", "_BumpMap", "_EmissionMap" };
            bool ft = true;
            foreach (var tn in texNames)
            {
                if (!mat.HasProperty(tn)) continue;
                var tex = mat.GetTexture(tn) as Texture2D;
                if (!ft) sb.Append(',');
                ft = false;
                sb.Append('"').Append(tn).Append("\":{");
                Field(sb, "name", tex != null ? tex.name : "");
                sb.Append(",\"size\":[").Append(tex != null ? tex.width : 0).Append(',')
                  .Append(tex != null ? tex.height : 0).Append("],");
                var sc = mat.GetTextureScale(tn);
                var of = mat.GetTextureOffset(tn);
                sb.Append("\"scale\":[").Append(N(sc.x)).Append(',').Append(N(sc.y)).Append("],");
                sb.Append("\"offset\":[").Append(N(of.x)).Append(',').Append(N(of.y)).Append("]");
                if (withTex && tex != null && seen.Add(tex.name))
                {
                    string file = SavePng(tex, texDir, seen.Count);
                    if (file != null) { sb.Append(','); Field(sb, "png", "tex/" + file); }
                }
                sb.Append('}');
            }
            sb.Append("}}");
            return sb.ToString();
        }

        private static string SavePng(Texture2D src, string dir, int idx)
        {
            try
            {
                string file = string.Format("{0:D3}_{1}.png", idx, Sanitize(src.name, 50));
                byte[] png;
                if (src.isReadable)
                {
                    png = src.EncodeToPNG();
                }
                else
                {
                    // 非可读贴图：先 blit 到临时 RT 再读回。Unity 6 只保留带 depthSlice 的重载。
                    RenderTexture rt = RenderTexture.GetTemporary(src.width, src.height, 0,
                                                RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
                    var prev = RenderTexture.active;
                    Graphics.Blit(src, rt, Vector2.one, Vector2.zero);
                    RenderTexture.active = rt;
                    var readable = new Texture2D(src.width, src.height, TextureFormat.RGBA32, false);
                    readable.ReadPixels(new Rect(0, 0, src.width, src.height), 0, 0);
                    readable.Apply();
                    RenderTexture.active = prev;
                    RenderTexture.ReleaseTemporary(rt);
                    png = readable.EncodeToPNG();
                    UnityEngine.Object.Destroy(readable);
                }
                if (png == null) return null;
                File.WriteAllBytes(Path.Combine(dir, file), png);
                return file;
            }
            catch (Exception e)
            {
                BepInEx.Logging.Logger.CreateLogSource("HSMeshDump").LogWarning("png fail " + src.name + ": " + e.Message);
                return null;
            }
        }

        /// <summary>写世界空间几何：pos / uv / 每个 submesh 的三角形索引。</summary>
        private static void WriteGeometry(string path, Mesh mesh, Matrix4x4 m)
        {
            var sb = new StringBuilder(1 << 20);
            var verts = mesh.vertices;
            var uvs = mesh.uv;
            var cols = mesh.colors;
            sb.Append("{\"name\":\"").Append(Esc(mesh.name)).Append("\",");
            sb.Append("\"pos\":[");
            for (int i = 0; i < verts.Length; i++)
            {
                Vector3 p = m.MultiplyPoint3x4(verts[i]);
                if (i > 0) sb.Append(',');
                sb.Append('[').Append(N(p.x)).Append(',').Append(N(p.y)).Append(',').Append(N(p.z)).Append(']');
            }
            sb.Append("],\"uv\":[");
            for (int i = 0; i < uvs.Length; i++)
            {
                if (i > 0) sb.Append(',');
                sb.Append('[').Append(N(uvs[i].x)).Append(',').Append(N(uvs[i].y)).Append(']');
            }
            sb.Append("],\"color\":[");
            if (cols != null && cols.Length == verts.Length)
            {
                for (int i = 0; i < cols.Length; i++)
                {
                    if (i > 0) sb.Append(',');
                    sb.Append('[').Append(N(cols[i].r)).Append(',').Append(N(cols[i].g)).Append(',')
                      .Append(N(cols[i].b)).Append(',').Append(N(cols[i].a)).Append(']');
                }
            }
            else
            {
                sb.Append("[1,1,1,1]");
            }
            sb.Append("],\"tris\":[");
            for (int s = 0; s < mesh.subMeshCount; s++)
            {
                if (s > 0) sb.Append(',');
                var tris = mesh.GetTriangles(s);
                sb.Append('[');
                for (int i = 0; i < tris.Length; i++)
                {
                    if (i > 0) sb.Append(',');
                    sb.Append(tris[i]);
                }
                sb.Append(']');
            }
            sb.Append("]}");
            File.WriteAllText(path, sb.ToString(), new UTF8Encoding(false));
        }

        private static string PathOf(Transform t, Transform root)
        {
            var stack = new List<string>();
            for (var cur = t; cur != null; cur = cur.parent)
            {
                stack.Add(cur.name);
                if (cur == root) break;
            }
            stack.Reverse();
            return string.Join("/", stack.ToArray());
        }

        private static Vector3 Abs(Vector3 v) => new Vector3(Mathf.Abs(v.x), Mathf.Abs(v.y), Mathf.Abs(v.z));

        private static string Sanitize(string s, int max)
        {
            if (string.IsNullOrEmpty(s)) return "unnamed";
            var sb = new StringBuilder(s.Length);
            foreach (char c in s)
            {
                if (char.IsLetterOrDigit(c) || c == '_' || c == '-') sb.Append(c);
                else sb.Append('_');
            }
            string r = sb.ToString();
            return r.Length > max ? r.Substring(0, max) : r;
        }

        private static void Field(StringBuilder sb, string key, string val)
        {
            sb.Append('"').Append(key).Append("\":\"").Append(Esc(val)).Append('"');
        }

        private static string Mat(Matrix4x4 m)
        {
            var sb = new StringBuilder(160);
            for (int r = 0; r < 4; r++)
                for (int c = 0; c < 4; c++)
                {
                    if (r + c > 0) sb.Append(',');
                    sb.Append(N(m[r, c]));
                }
            return sb.ToString();
        }

        private static string V(Vector3 v) => N(v.x) + "," + N(v.y) + "," + N(v.z);
        private static string C(Color c) => N(c.r) + "," + N(c.g) + "," + N(c.b) + "," + N(c.a);
        private static string N(float f) => f.ToString("0.######", CultureInfo.InvariantCulture);

        private static string Esc(string s)
        {
            if (string.IsNullOrEmpty(s)) return "";
            return s.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\n", "\\n").Replace("\r", "");
        }
    }
}
