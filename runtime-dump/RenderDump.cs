using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using BepInEx;
using Unity.Collections;
using UnityEngine;
using UnityEngine.Rendering;

namespace HSMeshDump
{
    /// <summary>
    /// v3：导出运行时「真实渲染状态」，不再靠猜。
    ///
    /// 为什么需要它（针对上一轮三个未解问题）：
    ///   1. 法力宝石偏透明 —— 需要知道该材质到底是 alpha blend / cutout / 还有垫层，
    ///      即 material.renderQueue + shader 的混合属性真值。
    ///   2. 攻击/血量宝石缺外框 —— 需要知道这几个 Mesh 的 subMeshCount 与 material 数组
    ///      是否 >1（外框极可能是独立 submesh + 独立材质/贴图），离线解析可能只拿到第一组。
    ///   3. RarityGemFrame 多渲染一个 —— 需要知道同名节点在场景里到底有几个、是否 active、
    ///      bounds 是否重合（多渲染 vs 我们错误实例化了两次）。
    ///
    /// 输出：
    ///   runtime_dump/render_<tag>_<hhmmss>.json  全量状态
    ///   runtime_dump/render_<tag>_<hhmmss>.tsv   一行一 Renderer 的摘要（人眼扫）
    ///   runtime_dump/shot_<tag>_<hhmmss>.png     当前帧截图（真值对照图）
    ///
    /// 用法：进游戏 -> 收藏里打开一张卡 -> F7（渲染 dump）/ F8（截图）。
    ///       检测到 Card_ 根节点时也会自动 dump 一次（最多 3 次）。
    /// </summary>
    [BepInPlugin("mse.hs.renderdump", "HS Render Dump", "4.0")]
    public class RenderDumpPlugin : BaseUnityPlugin
    {
        private const string OUT_ROOT = @"D:\tools\trae_projects\MSE_Hearthstone\runtime_dump";
        private const int MAX_RENDERERS = 4000;

        private int _autoDumps;
        private float _nextScan;
        private int _dbgSeq;

        // ---- 材质改写实验（判定宝石的「外环」「剑」到底来自哪一层）----
        // F4: 把发光层 _MainTex 换成纯红 1x1   F5: 换成全透明 1x1   F11: 恢复原贴图
        private static readonly Dictionary<Material, Texture> _origTex = new Dictionary<Material, Texture>();
        private static readonly Dictionary<Material, Texture> _origTex2 = new Dictionary<Material, Texture>();
        private static Texture2D _solidRed;
        private static Texture2D _solidClear;
        private static Texture2D _solidGreen;
        private static Texture2D _uvCalib;
        private static Texture2D _grayCalib;
        private static Texture2D _alphaRamp;
        private static Texture2D _flatWhite;

        /// <summary>
        /// UV 标定图：四象限纯色 + 16px 白网格 + 中心黑十字。
        /// 贴到宝石上后从截图即可反推 UV 方向、缩放与覆盖范围。
        /// 象限按 Unity 的 UV 定义（原点左下）：左下蓝 / 左上红 / 右下黄 / 右上绿。
        /// </summary>
        private static Texture2D UvCalib()
        {
            if (_uvCalib != null) return _uvCalib;
            const int S = 128;
            var t = new Texture2D(S, S, TextureFormat.RGBA32, false);
            var px = new Color[S * S];
            for (int y = 0; y < S; y++)
            {
                for (int x = 0; x < S; x++)
                {
                    bool left = x < S / 2, bottom = y < S / 2;
                    Color c = left
                        ? (bottom ? new Color(0f, 0f, 1f) : new Color(1f, 0f, 0f))
                        : (bottom ? new Color(1f, 1f, 0f) : new Color(0f, 1f, 0f));
                    if (x % 16 == 0 || y % 16 == 0) c = Color.white;
                    if (Mathf.Abs(x - S / 2) < 1 || Mathf.Abs(y - S / 2) < 1) c = Color.black;
                    px[y * S + x] = c;
                }
            }
            t.SetPixels(px);
            t.Apply();
            t.wrapMode = TextureWrapMode.Clamp;
            t.filterMode = FilterMode.Point;
            _uvCalib = t;
            return t;
        }

        /// <summary>
        /// 把指定材质的 _MainTex 换成 UV 标定图（mode=9）或恢复（mode=0）。
        /// 用于判定卡牌宝石网格的 UV 映射与贴图身份是否与离线解读一致。
        /// </summary>
        private void ReplaceGemTexture(int mode, string matFilter)
        {
            Transform root = FindCardRoot();
            if (root == null) { Logger.LogWarning("[RenderDump] no card root"); return; }
            int n = 0;
            foreach (var r in root.GetComponentsInChildren<Renderer>(true))
            {
                foreach (var m in r.materials)
                {
                    if (m == null || !m.HasProperty("_MainTex")) continue;
                    if (!m.name.Contains(matFilter)) continue;
                    if (!_origTex.ContainsKey(m)) _origTex[m] = m.GetTexture("_MainTex");
                    if (mode == 9) m.SetTexture("_MainTex", UvCalib());
                    else if (_origTex[m] != null) m.SetTexture("_MainTex", _origTex[m]);
                    Logger.LogInfo("[RenderDump] gem tex " + (mode == 9 ? "->UVCALIB " : "->restore ")
                                   + m.name + " on " + r.name);
                    n++;
                }
            }
            Logger.LogInfo("[RenderDump] gem textures rewritten, mode=" + mode
                           + ", filter=" + matFilter + ", materials=" + n);
        }

        /// <summary>
        /// 灰阶标定图：竖直 5 条（黑 / 25% / 50% / 75% / 白），alpha=1。
        /// 配合把 _ScrollingTex 换成纯黑，可分离出 _MainTex 与 _tint 的真实色彩运算：
        ///   输出 ≈ k·tint  → 乘法；输出 ≈ tint + k → 加法。
        /// </summary>
        private static Texture2D GrayCalib()
        {
            if (_grayCalib != null) return _grayCalib;
            const int S = 128;
            var t = new Texture2D(S, S, TextureFormat.RGBA32, false);
            var px = new Color[S * S];
            float[] lv = { 0f, 0.25f, 0.5f, 0.75f, 1f };
            for (int y = 0; y < S; y++)
            {
                for (int x = 0; x < S; x++)
                {
                    float g = lv[Mathf.Min(lv.Length - 1, x * lv.Length / S)];
                    px[y * S + x] = new Color(g, g, g, 1f);
                }
            }
            t.SetPixels(px);
            t.Apply();
            t.wrapMode = TextureWrapMode.Clamp;
            t.filterMode = FilterMode.Point;
            _grayCalib = t;
            return t;
        }

        /// <summary>
        /// 灰阶实验：法力宝石 _MainTex → 灰阶条，_ScrollingTex → 纯黑（隔离云纹）。
        /// </summary>
        private void GrayProbe(int mode)
        {
            Transform root = FindCardRoot();
            if (root == null) { Logger.LogWarning("[RenderDump] no card root"); return; }
            if (_solidClear == null) _solidClear = Solid(new Color(0f, 0f, 0f, 0f));
            var black = Solid(new Color(0f, 0f, 0f, 1f));
            int n = 0;
            foreach (var r in root.GetComponentsInChildren<Renderer>(true))
            {
                foreach (var m in r.materials)
                {
                    if (m == null || !m.name.Contains("Gem_Mana")) continue;
                    if (!_origTex.ContainsKey(m)) _origTex[m] = m.GetTexture("_MainTex");
                    if (!_origTex2.ContainsKey(m)) _origTex2[m] = m.GetTexture("_ScrollingTex");
                    if (mode == 0)
                    {
                        if (_origTex[m] != null) m.SetTexture("_MainTex", _origTex[m]);
                        if (_origTex2[m] != null) m.SetTexture("_ScrollingTex", _origTex2[m]);
                    }
                    else
                    {
                        m.SetTexture("_MainTex", GrayCalib());
                        m.SetTexture("_ScrollingTex", black);
                    }
                    n++;
                }
            }
            Logger.LogInfo("[RenderDump] gray probe mode=" + mode + ", materials=" + n);
        }

        /// <summary>
        /// 稀有度宝石探针。有两个对象，必须分开验证：
        ///   RarityGem      —— 宝石本体（AlphaMaskScroller，_MainTex=GenFX_RarityGems）
        ///   RarityGemFrame —— 底座/凹槽（Custom/Card/UnlitTexture，_MainTex=卡框图集）
        /// 按 F11 循环 4 步：
        ///   1 = RarityGem 贴图 → UV 标定图（读 UV 映射与覆盖范围）
        ///   2 = RarityGem 贴图 → 纯红（判断宝石本体是不是只由这一层决定）
        ///   3 = RarityGemFrame 贴图 → 纯绿（判断银白高光/底座是不是画在卡框图集里）
        ///   4 = 全部恢复
        /// </summary>
        private static int _rarityStep;

        private void RarityProbe()
        {
            Transform root = FindCardRoot();
            if (root == null) { Logger.LogWarning("[RenderDump] no card root"); return; }
            if (_solidRed == null) _solidRed = Solid(new Color(1f, 0f, 0f, 1f));
            if (_solidGreen == null) _solidGreen = Solid(new Color(0f, 1f, 0f, 1f));

            _rarityStep = _rarityStep % 4 + 1;
            int step = _rarityStep;
            int n = 0;
            foreach (var r in root.GetComponentsInChildren<Renderer>(true))
            {
                string gn = r.gameObject.name;
                bool isGem = gn == "RarityGem";
                bool isFrame = gn == "RarityGemFrame";
                if (!isGem && !isFrame) continue;
                foreach (var m in r.materials)
                {
                    if (m == null || !m.HasProperty("_MainTex")) continue;
                    if (!_origTex.ContainsKey(m)) _origTex[m] = m.GetTexture("_MainTex");
                    var orig = _origTex[m];
                    Texture2D want = null;
                    if (step == 1 && isGem) want = UvCalib();
                    else if (step == 2 && isGem) want = _solidRed;
                    else if (step == 3 && isFrame) want = _solidGreen;
                    if (want != null) m.SetTexture("_MainTex", want);
                    else if (orig != null) m.SetTexture("_MainTex", orig);
                    Logger.LogInfo("[RenderDump] rarity probe step=" + step + " | " + gn
                                   + " | mat=" + m.name
                                   + " | -> " + (want != null ? want.name : "orig"));
                    n++;
                }
            }
            Logger.LogInfo("[RenderDump] rarity probe done, step=" + step + ", materials=" + n);
        }

        /// <summary>
        /// alpha 语义探针（**决定性实验**）。
        ///
        /// 之前所有标定图（UvCalib / GrayCalib / 纯色）的 alpha 都是 1，
        /// 所以「_MainTex.a 到底怎么参与运算」从未被真正验证过 ——
        /// 之前两版着色公式只是猜。这里让 RGB 恒定、只让 alpha 变化：
        ///   _MainTex   = RGB(0.5) 恒定，alpha 竖直 5 段 1.0 / 0.75 / 0.5 / 0.25 / 0
        ///   _ScrollingTex = 纯白（1.0）
        /// 四条候选公式在 G 通道（_tint.g）上的期望值：
        ///   MainTex            + cloud*tint           -> 0.91 恒定
        ///   MainTex            + cloud*tint*a         -> 0.91 / 0.807 / 0.705 / 0.602 / 0.5
        ///   MainTex*a          + cloud*tint           -> 0.91 / 0.66  / 0.41  / 0.16  / 0.41
        ///   MainTex*a          + cloud*tint*a         -> 0.91 / 0.56  / 0.41  / 0.21  / 0.41
        /// 只要读出一条水平剖面，就能唯一确定是哪一条。
        /// </summary>
        private static Texture2D AlphaRamp()
        {
            if (_alphaRamp != null) return _alphaRamp;
            const int S = 128;
            var t = new Texture2D(S, S, TextureFormat.RGBA32, false);
            var px = new Color[S * S];
            float[] av = { 1f, 0.75f, 0.5f, 0.25f, 0f };
            for (int y = 0; y < S; y++)
                for (int x = 0; x < S; x++)
                {
                    float a = av[Mathf.Min(av.Length - 1, x * av.Length / S)];
                    px[y * S + x] = new Color(0.5f, 0.5f, 0.5f, a);
                }
            t.SetPixels(px);
            t.Apply();
            t.wrapMode = TextureWrapMode.Clamp;
            t.filterMode = FilterMode.Point;
            _alphaRamp = t;
            return t;
        }

        private static Texture2D FlatWhite()
        {
            if (_flatWhite != null) return _flatWhite;
            const int S = 8;
            var t = new Texture2D(S, S, TextureFormat.RGBA32, false);
            var px = new Color[S * S];
            for (int i = 0; i < px.Length; i++) px[i] = new Color(1f, 1f, 1f, 1f);
            t.SetPixels(px);
            t.Apply();
            t.wrapMode = TextureWrapMode.Repeat;
            t.filterMode = FilterMode.Point;
            _flatWhite = t;
            return t;
        }

        private void AlphaProbe(int mode)
        {
            Transform root = FindCardRoot();
            if (root == null) { Logger.LogWarning("[RenderDump] no card root"); return; }
            int n = 0;
            foreach (var r in root.GetComponentsInChildren<Renderer>(true))
            {
                string gn = r.gameObject.name;
                if (gn != "Gem_Mana" && gn != "RarityGem") continue;
                foreach (var m in r.materials)
                {
                    if (m == null || !m.HasProperty("_MainTex")) continue;
                    if (!_origTex.ContainsKey(m)) _origTex[m] = m.GetTexture("_MainTex");
                    if (!_origTex2.ContainsKey(m)) _origTex2[m] = m.GetTexture("_ScrollingTex");
                    if (mode == 1)
                    {
                        m.SetTexture("_MainTex", AlphaRamp());
                        if (m.HasProperty("_ScrollingTex")) m.SetTexture("_ScrollingTex", FlatWhite());
                    }
                    else
                    {
                        if (_origTex[m] != null) m.SetTexture("_MainTex", _origTex[m]);
                        if (m.HasProperty("_ScrollingTex") && _origTex2[m] != null)
                            m.SetTexture("_ScrollingTex", _origTex2[m]);
                    }
                    Logger.LogInfo("[RenderDump] alpha probe mode=" + mode + " | " + gn
                                   + " | mat=" + m.name);
                    n++;
                }
            }
            Logger.LogInfo("[RenderDump] alpha probe done, mode=" + mode + ", materials=" + n);
        }

        /// <summary>
        /// 云纹贡献探针：把所有带 _ScrollingTex 的宝石材质换成纯黑。
        /// 目的：判定宝石上的「亮银色金属圈」到底是画在 _MainTex 里，
        /// 还是由 _ScrollingTex × _tint 这一项加上去的。
        /// </summary>
        private void CloudBlackProbe(int mode)
        {
            Transform root = FindCardRoot();
            if (root == null) { Logger.LogWarning("[RenderDump] no card root"); return; }
            var black = Solid(new Color(0f, 0f, 0f, 1f));
            int n = 0;
            foreach (var r in root.GetComponentsInChildren<Renderer>(true))
            {
                foreach (var m in r.materials)
                {
                    if (m == null || !m.HasProperty("_ScrollingTex")) continue;
                    if (!_origTex2.ContainsKey(m)) _origTex2[m] = m.GetTexture("_ScrollingTex");
                    if (mode == 1) m.SetTexture("_ScrollingTex", black);
                    else if (_origTex2[m] != null) m.SetTexture("_ScrollingTex", _origTex2[m]);
                    Logger.LogInfo("[RenderDump] cloud probe mode=" + mode + " | " + r.name
                                   + " | mat=" + m.name);
                    n++;
                }
            }
            Logger.LogInfo("[RenderDump] cloud probe done, mode=" + mode + ", materials=" + n);
        }

        /// <summary>
        /// 宝石定位标尺：把法力/攻击/血量/稀有度四颗宝石的 _MainTex 换成纯绿、
        /// _ScrollingTex 换成纯黑，于是每颗宝石在屏幕上变成一块纯绿色块。
        /// 由此可以得到每颗宝石**精确的屏幕包围盒与轮廓**，
        /// 再回到正常画面按这个矩形裁剪，就能和我方图层做真正对齐的逐像素比较
        /// （避免色域掩膜把卡框金属也算进宝石）。
        /// </summary>
        private void GemMark(int mode)
        {
            Transform root = FindCardRoot();
            if (root == null) { Logger.LogWarning("[RenderDump] no card root"); return; }
            var green = Solid(new Color(0f, 1f, 0f, 1f));
            var black = Solid(new Color(0f, 0f, 0f, 1f));
            var names = new[] { "Gem_Mana", "Gem_Attack", "Gem_Health", "RarityGem" };
            int n = 0;
            foreach (var r in root.GetComponentsInChildren<Renderer>(true))
            {
                if (Array.IndexOf(names, r.gameObject.name) < 0) continue;
                foreach (var m in r.materials)
                {
                    if (m == null || !m.HasProperty("_MainTex")) continue;
                    if (!_origTex.ContainsKey(m)) _origTex[m] = m.GetTexture("_MainTex");
                    if (!_origTex2.ContainsKey(m)) _origTex2[m] = m.GetTexture("_ScrollingTex");
                    if (mode == 1)
                    {
                        m.SetTexture("_MainTex", green);
                        if (m.HasProperty("_ScrollingTex")) m.SetTexture("_ScrollingTex", black);
                    }
                    else
                    {
                        if (_origTex[m] != null) m.SetTexture("_MainTex", _origTex[m]);
                        if (m.HasProperty("_ScrollingTex") && _origTex2[m] != null)
                            m.SetTexture("_ScrollingTex", _origTex2[m]);
                    }
                    Logger.LogInfo("[RenderDump] gem mark mode=" + mode + " | " + r.gameObject.name);
                    n++;
                }
            }
            Logger.LogInfo("[RenderDump] gem mark done, mode=" + mode + ", materials=" + n);
        }

        private static Texture2D Solid(Color c)
        {
            var t = new Texture2D(1, 1, TextureFormat.RGBA32, false);
            t.SetPixel(0, 0, c);
            t.Apply();
            t.wrapMode = TextureWrapMode.Clamp;
            return t;
        }

        private void ReplaceGlowTextures(int mode)
        {
            Transform root = FindCardRoot();
            if (root == null) { Logger.LogWarning("[RenderDump] no card root"); return; }
            if (_solidRed == null) _solidRed = Solid(new Color(1f, 0f, 0f, 1f));
            if (_solidClear == null) _solidClear = Solid(new Color(0f, 0f, 0f, 0f));

            int n = 0;
            foreach (var r in root.GetComponentsInChildren<Renderer>(true))
            {
                foreach (var m in r.materials)
                {
                    if (m == null || m.shader == null) continue;
                    if (!m.shader.name.Contains("AlphaMaskScroller")) continue;
                    if (!_origTex.ContainsKey(m))
                        _origTex[m] = m.HasProperty("_MainTex") ? m.GetTexture("_MainTex") : null;

                    if (mode == 0)
                    {
                        if (_origTex[m] != null) m.SetTexture("_MainTex", _origTex[m]);
                    }
                    else if (mode == 1) m.SetTexture("_MainTex", _solidRed);
                    else m.SetTexture("_MainTex", _solidClear);
                    n++;
                }
            }
            Logger.LogInfo("[RenderDump] glow textures rewritten, mode=" + mode + ", materials=" + n);
        }

        /// <summary>卡框层（Custom/Card/*）：换成纯绿，判定宝石的金属外环/剑是不是画在卡框图集里。</summary>
        private void ReplaceFrameTextures(int mode)
        {
            Transform root = FindCardRoot();
            if (root == null) { Logger.LogWarning("[RenderDump] no card root"); return; }
            if (_solidGreen == null) _solidGreen = Solid(new Color(0f, 1f, 0f, 1f));

            int n = 0;
            foreach (var r in root.GetComponentsInChildren<Renderer>(true))
            {
                foreach (var m in r.materials)
                {
                    if (m == null || m.shader == null) continue;
                    if (!m.shader.name.StartsWith("Custom/Card/")) continue;
                    if (m.HasProperty("_MainTex"))
                    {
                        if (!_origTex.ContainsKey(m)) _origTex[m] = m.GetTexture("_MainTex");
                        var orig = _origTex[m];
                        if (mode == 3) m.SetTexture("_MainTex", _solidGreen);
                        else if (orig != null) m.SetTexture("_MainTex", orig);
                    }
                    if (m.HasProperty("_SecondTex"))
                    {
                        if (!_origTex2.ContainsKey(m)) _origTex2[m] = m.GetTexture("_SecondTex");
                        var orig2 = _origTex2[m];
                        if (mode == 3) m.SetTexture("_SecondTex", _solidGreen);
                        else if (orig2 != null) m.SetTexture("_SecondTex", orig2);
                    }
                    n++;
                }
            }
            Logger.LogInfo("[RenderDump] frame textures rewritten, mode=" + mode + ", materials=" + n);
        }

        private void Awake()
        {
            try { Directory.CreateDirectory(OUT_ROOT); } catch { }
            Logger.LogInfo("[RenderDump] v3.3 ready | F6=实时几何 F7=渲染状态 F8=截图 | F3=卡框绿 F4=发光红 F5=发光透明 F2=全恢复 | F9=法力宝石UV标定 F10=恢复法力贴图");
            ScanCameras("awake");
        }

        private void Update()
        {
            try
            {
                if (Input.GetKeyDown(KeyCode.F7)) { StartCoroutine(DumpRoutine("manual")); return; }
                if (Input.GetKeyDown(KeyCode.F8)) { StartCoroutine(ShotRoutine("manual")); return; }
                if (Input.GetKeyDown(KeyCode.F6)) { StartCoroutine(GeometryRoutine("manual")); return; }
                if (Input.GetKeyDown(KeyCode.F4)) { ReplaceGlowTextures(1); StartCoroutine(ShotRoutine("red_" + _dbgSeq++)); return; }
                if (Input.GetKeyDown(KeyCode.F5)) { ReplaceGlowTextures(2); StartCoroutine(ShotRoutine("clear_" + _dbgSeq++)); return; }
                // F11 = 稀有度宝石探针（1=UV标定 2=宝石纯红 3=底座纯绿 4=恢复）
                if (Input.GetKeyDown(KeyCode.F11)) { RarityProbe(); StartCoroutine(ShotRoutine("rarity" + _rarityStep + "_" + _dbgSeq++)); return; }
                if (Input.GetKeyDown(KeyCode.F3)) { ReplaceFrameTextures(3); StartCoroutine(ShotRoutine("green_" + _dbgSeq++)); return; }
                if (Input.GetKeyDown(KeyCode.F2)) { ReplaceGlowTextures(0); ReplaceFrameTextures(4); StartCoroutine(ShotRoutine("restore_" + _dbgSeq++)); return; }
                // F9 = 法力宝石贴图 → UV 标定图；F10 = 恢复法力宝石贴图
                if (Input.GetKeyDown(KeyCode.F9)) { ReplaceGemTexture(9, "Gem_Mana"); StartCoroutine(ShotRoutine("uvmana_" + _dbgSeq++)); return; }
                if (Input.GetKeyDown(KeyCode.F10)) { ReplaceGemTexture(0, "Gem_Mana"); GrayProbe(0); StartCoroutine(ShotRoutine("uvmana_restore_" + _dbgSeq++)); return; }
                // F12 = 灰阶探针（MainTex→灰阶条，ScrollingTex→纯黑），判定 tint 是乘还是加
                if (Input.GetKeyDown(KeyCode.F12)) { GrayProbe(1); StartCoroutine(ShotRoutine("gray_" + _dbgSeq++)); return; }
                // Home/End = alpha 语义探针（法力宝石 + 稀有度宝石）
                if (Input.GetKeyDown(KeyCode.Home)) { AlphaProbe(1); StartCoroutine(ShotRoutine("alpha_" + _dbgSeq++)); return; }
                if (Input.GetKeyDown(KeyCode.End)) { AlphaProbe(0); StartCoroutine(ShotRoutine("alpharestore_" + _dbgSeq++)); return; }

                PollCommandFile();

                if (Time.unscaledTime < _nextScan) return;
                _nextScan = Time.unscaledTime + 2f;
                if (_autoDumps >= 3) return;

                var root = FindCardRoot();
                if (root == null) return;
                _autoDumps++;
                Logger.LogInfo("[RenderDump] card root detected: " + root.name);
                StartCoroutine(DumpRoutine("auto_" + root.name));
            }
            catch (Exception e)
            {
                Logger.LogError("[RenderDump] update failed: " + e);
            }
        }

        // ---------------------------------------------------------------- 触发

        private IEnumerator DumpRoutine(string tag)
        {
            yield return new WaitForEndOfFrame();

            string stamp = DateTime.Now.ToString("HHmmss");
            string baseName = "render_" + Sanitize(tag) + "_" + stamp;
            Transform cardRoot = FindCardRoot();
            GameObject cardGo = cardRoot != null ? cardRoot.gameObject : null;

            var renderers = CollectRenderers();
            Logger.LogInfo("[RenderDump] dumping " + renderers.Count + " renderers -> " + baseName);

            var json = new StringBuilder(1 << 20);
            var tsv = new StringBuilder(1 << 16);

            json.Append("{\n");
            json.Append("  \"tag\": \"").Append(Esc(tag)).Append("\",\n");
            json.Append("  \"time\": \"").Append(DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")).Append("\",\n");
            json.Append("  \"cardRoot\": \"").Append(Esc(cardRoot != null ? PathOf(cardRoot) : "")).Append("\",\n");
            json.Append("  \"screen\": { \"w\": ").Append(Screen.width).Append(", \"h\": ").Append(Screen.height)
                .Append(", \"dpi\": ").Append(Screen.dpi.ToString(CultureInfo.InvariantCulture)).Append(" },\n");

            AppendCameras(json);
            AppendQuality(json);

            json.Append("  \"renderers\": [\n");
            tsv.Append("inCard\tenabled\tvisible\tinstanceId\tpath\tshader\tshaderQ\tmatQ\tsortingOrder\tpriority\tmatCount\tsubMesh\tvertCount\ttex\tscreenRect\n");

            for (int i = 0; i < renderers.Count; i++)
            {
                Renderer r = renderers[i];
                bool inCard = cardGo != null && r.transform.IsChildOf(cardRoot);

                if (i > 0) json.Append(",\n");
                AppendRenderer(json, tsv, r, inCard);

                Logger.LogInfo(string.Format(CultureInfo.InvariantCulture,
                    "[RenderDump] #{0} {1} enabled={2} vis={3} mats={4} shader={5}",
                    i, PathOf(r.transform), r.enabled, r.isVisible,
                    r.sharedMaterials != null ? r.sharedMaterials.Length : 0,
                    r.sharedMaterial != null && r.sharedMaterial.shader != null ? r.sharedMaterial.shader.name : "-"));
            }

            json.Append("\n  ]\n}\n");

            string jsonPath = Path.Combine(OUT_ROOT, baseName + ".json");
            string tsvPath = Path.Combine(OUT_ROOT, baseName + ".tsv");
            File.WriteAllText(jsonPath, json.ToString(), new UTF8Encoding(false));
            File.WriteAllText(tsvPath, tsv.ToString(), new UTF8Encoding(false));
            Logger.LogInfo("[RenderDump] wrote " + jsonPath);
            Logger.LogInfo("[RenderDump] wrote " + tsvPath);

            StartCoroutine(ShotRoutine(tag + "_same"));
        }

        /// <summary>导出当前卡牌的实时几何：顶点 / UV / 三角形 / 世界矩阵 / 材质槽。
        /// 这是「宝石尺寸偏大、位置略偏上」这类问题的唯一真值来源：
        /// prefab 静止姿态 ≠ 运行时姿态（宝石带 Animation / 被代码改 scale）。</summary>
        private IEnumerator GeometryRoutine(string tag)
        {
            yield return new WaitForEndOfFrame();
            try
            {
                Transform root = FindCardRoot();
                if (root == null)
                {
                    Logger.LogWarning("[RenderDump] geometry: no card root found");
                    yield break;
                }

                string stamp = DateTime.Now.ToString("HHmmss");
                string path = Path.Combine(OUT_ROOT, "geom_" + Sanitize(tag) + "_" + stamp + ".json");

                var sb = new StringBuilder(1 << 24);
                sb.Append("{\n");
                sb.Append("  \"root\": \"").Append(Esc(PathOf(root))).Append("\",\n");
                sb.Append("  \"rootMatrix\": ").Append(M4(root.localToWorldMatrix)).Append(",\n");
                sb.Append("  \"items\": [\n");

                var renderers = root.GetComponentsInChildren<Renderer>(true);
                int n = 0;
                foreach (var r in renderers)
                {
                    Mesh mesh = null;
                    var smr = r as SkinnedMeshRenderer;
                    if (smr != null) mesh = smr.sharedMesh;
                    else
                    {
                        var mf = r.GetComponent<MeshFilter>();
                        if (mf != null) mesh = mf.sharedMesh;
                    }
                    if (mesh == null) continue;

                    if (n++ > 0) sb.Append(",\n");
                    sb.Append("    { \"path\": \"").Append(Esc(PathOf(r.transform))).Append("\",\n");
                    sb.Append("      \"mesh\": \"").Append(Esc(mesh.name)).Append("\",\n");
                    sb.Append("      \"enabled\": ").Append(r.enabled ? "true" : "false").Append(",\n");
                    sb.Append("      \"matrix\": ").Append(M4(r.transform.localToWorldMatrix)).Append(",\n");

                    var mats = r.sharedMaterials;
                    sb.Append("      \"materials\": [");
                    for (int i = 0; i < mats.Length; i++)
                    {
                        if (i > 0) sb.Append(",");
                        sb.Append("\"").Append(Esc(mats[i] != null ? mats[i].name : "")).Append("\"");
                    }
                    sb.Append("],\n");

                    Vector3[] verts;
                    Vector2[] uvs;
                    int[][] subtris;
                    if (!ReadMeshAll(mesh, out verts, out uvs, out subtris))
                    {
                        sb.Append("      \"error\": \"mesh unreadable\" }");
                        continue;
                    }

                    sb.Append("      \"verts\": [");
                    for (int i = 0; i < verts.Length; i++)
                    {
                        if (i > 0) sb.Append(",");
                        sb.Append(F6(verts[i].x)).Append(",").Append(F6(verts[i].y)).Append(",").Append(F6(verts[i].z));
                    }
                    sb.Append("],\n");

                    sb.Append("      \"uvs\": [");
                    for (int i = 0; i < uvs.Length; i++)
                    {
                        if (i > 0) sb.Append(",");
                        sb.Append(F6(uvs[i].x)).Append(",").Append(F6(uvs[i].y));
                    }
                    sb.Append("],\n");

                    sb.Append("      \"subMeshes\": [");
                    for (int s = 0; s < subtris.Length; s++)
                    {
                        if (s > 0) sb.Append(",");
                        sb.Append("{\"i\":").Append(s).Append(",\"tris\":[");
                        int[] tris = subtris[s] ?? new int[0];
                        for (int i = 0; i < tris.Length; i++)
                        {
                            if (i > 0) sb.Append(",");
                            sb.Append(tris[i]);
                        }
                        sb.Append("]}");
                    }
                    sb.Append("] }");
                }

                sb.Append("\n  ]\n}\n");
                File.WriteAllText(path, sb.ToString(), new UTF8Encoding(false));
                Logger.LogInfo("[RenderDump] wrote " + path + " (" + n + " meshes)");
            }
            catch (Exception e)
            {
                Logger.LogError("[RenderDump] geometry dump failed: " + e);
            }
        }

        /// <summary>
        /// 读取任意 Mesh 的顶点 / UV / 索引。
        ///
        /// 注意：本版本 UnityEngine.CoreModule 里 `Mesh.MeshData` 只暴露了 m_Ptr，
        /// `AcquireReadOnlyMeshData` 返回的 MeshDataArray 也是空的（反编译确认），
        /// 所以「运行时绕过 isReadable 直接读底层数据」这条路在本客户端上走不通。
        /// 不可读网格（宝石的 polySurface6 等）一律离线用 mesh6.py 从 bundle 的
        /// `.resS` 解出，插件侧只导出可读网格。
        /// </summary>
        private static bool ReadMeshAll(Mesh mesh, out Vector3[] verts, out Vector2[] uvs, out int[][] subtris)
        {
            verts = null; uvs = null; subtris = null;
            if (mesh == null) return false;
            try
            {
                if (!mesh.isReadable) return false;   // 交给离线 mesh6.py
                verts = mesh.vertices;
                uvs = mesh.uv;
                subtris = new int[mesh.subMeshCount][];
                for (int s = 0; s < mesh.subMeshCount; s++)
                    subtris[s] = mesh.GetTriangles(s);
                return verts != null && verts.Length > 0;
            }
            catch (Exception e)
            {
                Debug.LogWarning("[RenderDump] ReadMeshAll failed for " + mesh.name + ": " + e.Message);
                return false;
            }
        }

        private static string F6(float f)
        {
            if (float.IsNaN(f) || float.IsInfinity(f)) return "0";
            return f.ToString("0.######", CultureInfo.InvariantCulture);
        }

        // ---------------------------------------------------------------- 文件触发
        // 键盘注入偶尔会被系统/输入法截胡，这里再给一条不依赖按键的通道：
        // 往 runtime_dump/cmd.txt 写一行命令，插件轮询到就执行并删掉文件。
        private float _nextCmd;

        private void PollCommandFile()
        {
            if (Time.unscaledTime < _nextCmd) return;
            _nextCmd = Time.unscaledTime + 0.4f;
            string p = Path.Combine(OUT_ROOT, "cmd.txt");
            if (!File.Exists(p)) return;
            string cmd;
            try
            {
                cmd = File.ReadAllText(p).Trim().ToLowerInvariant();
                File.Delete(p);
            }
            catch { return; }
            Logger.LogInfo("[RenderDump] cmd=" + cmd);
            switch (cmd)
            {
                case "geom": StartCoroutine(GeometryRoutine("cmd")); break;
                case "dump": StartCoroutine(DumpRoutine("cmd")); break;
                case "textdump": StartCoroutine(TextDumpRoutine("cmd")); break;
                case "fontdump": StartCoroutine(FontDumpRoutine("cmd")); break;
                case "treedump": StartCoroutine(TreeDumpRoutine("cmd")); break;
                case "textshot": StartCoroutine(TextShotRoutine("cmd")); break;
                case "shot": StartCoroutine(ShotRoutine("cmd")); break;
                case "red": ReplaceGlowTextures(1); StartCoroutine(ShotRoutine("red")); break;
                case "clear": ReplaceGlowTextures(2); StartCoroutine(ShotRoutine("clear")); break;
                case "green": ReplaceFrameTextures(3); StartCoroutine(ShotRoutine("green")); break;
                case "restore": ReplaceGlowTextures(0); ReplaceFrameTextures(4); StartCoroutine(ShotRoutine("restore")); break;
                case "alpha": AlphaProbe(1); StartCoroutine(ShotRoutine("alpha")); break;
                case "alpharestore": AlphaProbe(0); StartCoroutine(ShotRoutine("alpharestore")); break;
                case "rarity": RarityProbe(); StartCoroutine(ShotRoutine("rarity" + _rarityStep)); break;
                case "uvmana": ReplaceGemTexture(9, "Gem_Mana"); StartCoroutine(ShotRoutine("uvmana")); break;
                case "uvrestore": ReplaceGemTexture(0, "Gem_Mana"); StartCoroutine(ShotRoutine("uvrestore")); break;
                case "gray": GrayProbe(1); StartCoroutine(ShotRoutine("gray")); break;
                case "grayrestore": GrayProbe(0); StartCoroutine(ShotRoutine("grayrestore")); break;
                case "cloudblack": CloudBlackProbe(1); StartCoroutine(ShotRoutine("cloudblack")); break;
                case "cloudrestore": CloudBlackProbe(0); StartCoroutine(ShotRoutine("cloudrestore")); break;
                case "gemmark": GemMark(1); StartCoroutine(ShotRoutine("gemmark")); break;
                case "gemunmark": GemMark(0); StartCoroutine(ShotRoutine("gemunmark")); break;
                default: Logger.LogWarning("[RenderDump] unknown cmd: " + cmd); break;
            }
        }

        private IEnumerator ShotRoutine(string tag)
        {
            yield return new WaitForEndOfFrame();
            try
            {
                string stamp = DateTime.Now.ToString("HHmmss");
                string path = Path.Combine(OUT_ROOT, "shot_" + Sanitize(tag) + "_" + stamp + ".png");
                int w = Screen.width, h = Screen.height;
                var tex = new Texture2D(w, h, TextureFormat.RGB24, false);
                tex.ReadPixels(new Rect(0, 0, w, h), 0, 0);
                tex.Apply();
                File.WriteAllBytes(path, tex.EncodeToPNG());
                UnityEngine.Object.Destroy(tex);
                Logger.LogInfo("[RenderDump] wrote " + path + " (" + w + "x" + h + ")");
            }
            catch (Exception e)
            {
                Logger.LogError("[RenderDump] screenshot failed: " + e);
            }
        }

        // ---------------------------------------------------------------- 采集

        // ---------------------------------------------------------------- 文字层 dump（v3.5）
        // 一次拿到「文字到底多大」的真值：UberText 参数 + TextMesh 生成的网格
        // （世界坐标顶点 → 字高/字宽）+ RT 里那张文字图（名字条带用的就是它）。
        // 用法：进收藏/牌库看到大卡 → cmd.txt 写 textdump
        private IEnumerator TextDumpRoutine(string tag)
        {
            yield return new WaitForEndOfFrame();
            string stamp = DateTime.Now.ToString("HHmmss");
            string dir = Path.Combine(OUT_ROOT, "text_" + Sanitize(tag) + "_" + stamp);
            try { Directory.CreateDirectory(dir); } catch { }

            Transform cardRoot = FindCardRoot();
            string rootPath = cardRoot != null ? PathOf(cardRoot) : "";
            Logger.LogInfo("[RenderDump] textdump root=" + rootPath);

            var tsv = new StringBuilder();
            tsv.Append("path\tgo\tactive\ttext\tfontSize\tcharSize\twidth\theight\tlineSpacing\talign\tanchor\toutline\toutlineSize\toutlineColor\ttextColor\trtt\tresolution\trenderOn\ttmName\ttmText\ttmFontSize\ttmCharSize\ttmAnchor\ttmAlign\ttmColor\ttmPos\ttmScale\tboundsMin\tboundsMax\tmeshVerts\tmeshMin\tmeshMax\ttexKind\ttexName\ttexSize\tpng\n");
            var json = new StringBuilder(1 << 20);
            json.Append("{\n  \"tag\": ").Append(Q(tag)).Append(",\n");
            json.Append("  \"root\": ").Append(Q(rootPath)).Append(",\n");
            json.Append("  \"screen\": { \"w\": ").Append(Screen.width).Append(", \"h\": ").Append(Screen.height).Append(" },\n");
            // 卡牌根节点的世界矩阵 + 世界包围盒：用来把各文字元素的 rendererBounds
            // 换算回**卡体本地坐标**（除以根缩放即可得到与 prefab 同一套单位）。
            if (cardRoot != null)
            {
                json.Append("  \"rootWorld\": ").Append(M4(cardRoot.localToWorldMatrix)).Append(",\n");
                Vector3 rmins = Vector3.zero, rmaxs = Vector3.zero;
                bool first = true;
                foreach (var rd in cardRoot.GetComponentsInChildren<Renderer>())
                {
                    if (rd == null || !rd.enabled) continue;
                    var bb = rd.bounds;
                    if (first) { rmins = bb.min; rmaxs = bb.max; first = false; }
                    else { rmins = Vector3.Min(rmins, bb.min); rmaxs = Vector3.Max(rmaxs, bb.max); }
                }
                json.Append("  \"rootBounds\": { \"min\": ").Append(V3(rmins))
                    .Append(", \"max\": ").Append(V3(rmaxs)).Append(" },\n");
            }
            json.Append("  \"texts\": [\n");

            int n = 0, savedTex = 0;
            var seenTex = new Dictionary<string, string>();
            var allTextMeshes = Resources.FindObjectsOfTypeAll<TextMesh>();

            foreach (var mb in Resources.FindObjectsOfTypeAll<MonoBehaviour>())
            {
                if (mb == null || mb.GetType().Name != "UberText") continue;
                var go = mb.gameObject;
                if (go == null || !go.scene.IsValid() || !go.activeInHierarchy) continue;
                var tr = mb.transform;
                if (cardRoot != null && !tr.IsChildOf(cardRoot)) continue;

                string path = PathOf(tr);
                string text = Prop(mb, "Text") as string ?? "";
                int fontSize = ToInt(Prop(mb, "FontSize"));
                float charSize = ToFloat(Prop(mb, "CharacterSize"));
                float width = ToFloat(Prop(mb, "Width"));
                float height = ToFloat(Prop(mb, "Height"));
                float lineSpacing = ToFloat(Prop(mb, "LineSpacing"));
                string align = ToStr(Prop(mb, "Alignment"));
                string anchor = ToStr(Prop(mb, "Anchor"));
                bool outline = ToBool(Prop(mb, "Outline"));
                float outlineSize = ToFloat(Prop(mb, "OutlineSize"));
                Color outlineColor = ToColor(Prop(mb, "OutlineColor"));
                Color textColor = ToColor(Prop(mb, "TextColor"));
                bool rtt = ToBool(Prop(mb, "RenderToTexture"));
                int resolution = ToInt(Prop(mb, "TextureResolution"));
                var renderOn = Prop(mb, "RenderOnObject") as GameObject;

                TextMesh tm = null;
                foreach (Transform ch in go.transform)
                {
                    if (ch.name.StartsWith("UberText_RenderObject_"))
                    {
                        tm = ch.GetComponent<TextMesh>();
                        if (tm != null) break;
                    }
                }
                if (tm == null)
                {
                    string want = "UberText_RenderObject_" + go.name;
                    foreach (var c in allTextMeshes)
                    {
                        if (c != null && c.name == want && c.gameObject.scene.IsValid())
                        { tm = c; break; }
                    }
                }

                var tmRenderer = tm != null ? tm.GetComponent<Renderer>() : null;
                Renderer r = null;
                if (renderOn != null) r = renderOn.GetComponent<Renderer>();
                if (r == null) r = tmRenderer;
                if (r == null) r = go.GetComponent<Renderer>();

                Material mat = r != null ? r.sharedMaterial : null;
                Texture tex = mat != null ? mat.mainTexture : null;

                string png = "";
                string texKind = tex == null ? "none" : (tex is RenderTexture ? "RT" : tex.GetType().Name);
                string texSize = tex == null ? "" : tex.width + "x" + tex.height;
                if (tex != null) png = SaveTexturePng(tex, dir, seenTex, ref savedTex);

                StringBuilder meshMin = new StringBuilder(), meshMax = new StringBuilder();
                int vcount = 0;
                var wmin = new Vector3(float.MaxValue, float.MaxValue, float.MaxValue);
                var wmax = new Vector3(float.MinValue, float.MinValue, float.MinValue);
                var vertsWorld = new List<Vector3>();
                if (tm != null)
                {
                    var mf = tm.GetComponent<MeshFilter>();
                    Mesh mesh = mf != null ? mf.sharedMesh : null;
                    if (mesh == null && mf != null) mesh = mf.mesh;
                    if (mesh != null)
                    {
                        var vs = mesh.vertices;
                        vcount = vs.Length;
                        var M = tm.transform.localToWorldMatrix;
                        meshMin.Append(V3(mesh.bounds.min)).Append(" ").Append(V3(mesh.bounds.max));
                        for (int i = 0; i < vs.Length; i++)
                        {
                            var w = M.MultiplyPoint3x4(vs[i]);
                            if (i < 600) vertsWorld.Add(w);
                            wmin = Vector3.Min(wmin, w);
                            wmax = Vector3.Max(wmax, w);
                        }
                        meshMin.Clear();
                        meshMin.Append(V3(wmin)).Append(" ").Append(V3(wmax));
                    }
                }

                Bounds b = r != null ? r.bounds : new Bounds();
                Vector3 tmPos = tm != null ? tm.transform.position : Vector3.zero;
                Vector3 tmScale = tm != null ? tm.transform.lossyScale : Vector3.one;

                string safeText = (text ?? "").Replace('\t', ' ').Replace("\n", "\\n").Replace('\r', ' ');
                if (safeText.Length > 120) safeText = safeText.Substring(0, 120);

                tsv.Append(path).Append('\t').Append(go.name).Append('\t').Append(go.activeInHierarchy ? "1" : "0")
                   .Append('\t').Append(safeText)
                   .Append('\t').Append(fontSize).Append('\t').Append(Fmt(charSize))
                   .Append('\t').Append(Fmt(width)).Append('\t').Append(Fmt(height))
                   .Append('\t').Append(Fmt(lineSpacing)).Append('\t').Append(align).Append('\t').Append(anchor)
                   .Append('\t').Append(outline ? "1" : "0").Append('\t').Append(Fmt(outlineSize))
                   .Append('\t').Append(C4(outlineColor)).Append('\t').Append(C4(textColor))
                   .Append('\t').Append(rtt ? "1" : "0").Append('\t').Append(resolution)
                   .Append('\t').Append(renderOn != null ? renderOn.name : "")
                   .Append('\t').Append(tm != null ? tm.name : "")
                   .Append('\t').Append(tm != null ? (tm.text ?? "").Replace('\t', ' ').Replace("\n", "\\n") : "")
                   .Append('\t').Append(tm != null ? tm.fontSize.ToString() : "")
                   .Append('\t').Append(tm != null ? Fmt(tm.characterSize) : "")
                   .Append('\t').Append(tm != null ? tm.anchor.ToString() : "")
                   .Append('\t').Append(tm != null ? tm.alignment.ToString() : "")
                   .Append('\t').Append(tm != null ? C4(tm.color) : "")
                   .Append('\t').Append(V3(tmPos)).Append('\t').Append(V3(tmScale))
                   .Append('\t').Append(V3(b.min)).Append('\t').Append(V3(b.max))
                   .Append('\t').Append(vcount).Append('\t').Append(meshMin.ToString())
                   .Append('\t').Append(texKind).Append('\t').Append(tex != null ? tex.name : "")
                   .Append('\t').Append(texSize).Append('\t').Append(png)
                   .Append('\n');

                if (n > 0) json.Append(",\n");
                json.Append("    {\n");
                json.Append("      \"path\": ").Append(Q(path)).Append(",\n");
                json.Append("      \"text\": ").Append(Q(text)).Append(",\n");
                json.Append("      \"fontSize\": ").Append(fontSize).Append(",\n");
                json.Append("      \"characterSize\": ").Append(Fmt(charSize)).Append(",\n");
                json.Append("      \"width\": ").Append(Fmt(width)).Append(",\n");
                json.Append("      \"height\": ").Append(Fmt(height)).Append(",\n");
                json.Append("      \"lineSpacing\": ").Append(Fmt(lineSpacing)).Append(",\n");
                json.Append("      \"alignment\": ").Append(Q(align)).Append(",\n");
                json.Append("      \"anchor\": ").Append(Q(anchor)).Append(",\n");
                json.Append("      \"outline\": ").Append(outline ? "true" : "false").Append(",\n");
                json.Append("      \"outlineSize\": ").Append(Fmt(outlineSize)).Append(",\n");
                json.Append("      \"outlineColor\": ").Append(C4Json(outlineColor)).Append(",\n");
                json.Append("      \"textColor\": ").Append(C4Json(textColor)).Append(",\n");
                json.Append("      \"renderToTexture\": ").Append(rtt ? "true" : "false").Append(",\n");
                json.Append("      \"resolution\": ").Append(resolution).Append(",\n");
                json.Append("      \"renderOn\": ").Append(Q(renderOn != null ? PathOf(renderOn.transform) : "")).Append(",\n");
                json.Append("      \"tm\": {\n");
                json.Append("        \"name\": ").Append(Q(tm != null ? tm.name : "")).Append(",\n");
                json.Append("        \"text\": ").Append(Q(tm != null ? tm.text : "")).Append(",\n");
                json.Append("        \"fontSize\": ").Append(tm != null ? tm.fontSize : 0).Append(",\n");
                json.Append("        \"characterSize\": ").Append(tm != null ? Fmt(tm.characterSize) : "0").Append(",\n");
                json.Append("        \"anchor\": ").Append(Q(tm != null ? tm.anchor.ToString() : "")).Append(",\n");
                json.Append("        \"alignment\": ").Append(Q(tm != null ? tm.alignment.ToString() : "")).Append(",\n");
                json.Append("        \"color\": ").Append(C4Json(tm != null ? tm.color : Color.white)).Append(",\n");
                var tmf = tm != null ? tm.font : null;
                json.Append("        \"font\": ").Append(Q(tmf != null ? tmf.name : ""));
                try
                {
                    json.Append(", \"fontSize\": ").Append(tmf != null ? tmf.fontSize : 0);
                }
                catch { }
                json.Append(",\n");
                json.Append("        \"pos\": ").Append(V3(tmPos)).Append(",\n");
                json.Append("        \"lossyScale\": ").Append(V3(tmScale)).Append(",\n");
                json.Append("        \"meshVerts\": ").Append(vcount).Append(",\n");
                json.Append("        \"worldMin\": ").Append(V3(wmin)).Append(",\n");
                json.Append("        \"worldMax\": ").Append(V3(wmax)).Append("\n");
                json.Append("      },\n");
                json.Append("      \"rendererBounds\": { \"min\": ").Append(V3(b.min))
                    .Append(", \"max\": ").Append(V3(b.max)).Append(" },\n");
                json.Append("      \"mat\": { \"name\": ").Append(Q(mat != null ? mat.name : ""))
                    .Append(", \"shader\": ").Append(Q(mat != null && mat.shader != null ? mat.shader.name : ""))
                    .Append(", \"queue\": ").Append(mat != null ? mat.renderQueue : -1).Append(" },\n");
                json.Append("      \"tex\": { \"kind\": ").Append(Q(texKind))
                    .Append(", \"name\": ").Append(Q(tex != null ? tex.name : ""))
                    .Append(", \"size\": ").Append(Q(texSize))
                    .Append(", \"png\": ").Append(Q(png)).Append(" },\n");
                json.Append("      \"world\": ").Append(M4(tr.localToWorldMatrix)).Append(",\n");
                json.Append("      \"vertsWorld\": [");
                for (int i = 0; i < vertsWorld.Count; i++)
                {
                    if (i > 0) json.Append(",");
                    json.Append(V3(vertsWorld[i]));
                }
                json.Append("]\n    }");
                n++;
            }

            json.Append("\n  ]\n}\n");
            string jp = Path.Combine(dir, "text.json");
            string tp = Path.Combine(dir, "text.tsv");
            File.WriteAllText(jp, json.ToString(), new UTF8Encoding(false));
            File.WriteAllText(tp, tsv.ToString(), new UTF8Encoding(false));
            Logger.LogInfo("[RenderDump] textdump wrote " + n + " texts, " + savedTex + " textures -> " + dir);

            StartCoroutine(ShotRoutine(tag + "_textsame"));
        }

        // ---------------------------------------------------------------- 字体 / 排版真值（v3.9）
        // 目的：文字层不再从截图反解，全部走客户端真值。
        //   ① Font 资产：别名 + m_FontNames（真实字族）+ fontSize/ascent/lineHeight + 图集尺寸与 PNG
        //   ② tm.text：客户端**排版后**的字符串，含 <material=1> 粗体区间与 \n 断行 —— 断行/粗细真值
        //   ③ 每个字符的 CharacterInfo：advance / 字形框 / UV —— 字宽与字形尺寸的真值
        //   ④ renderer 全部材质：粗体走 material 1；_BoldOffset / _TexelSize 是粗体扩张的真值
        //   ⑤ 文字节点在**卡体本地坐标系**里的矩阵 —— 排版框位置的真值
        // 用法：cmd.txt 写 fontdump（进收藏、点开大卡之后）
        private IEnumerator FontDumpRoutine(string tag)
        {
            yield return new WaitForEndOfFrame();
            string stamp = DateTime.Now.ToString("HHmmss");
            string dir = Path.Combine(OUT_ROOT, "font_" + Sanitize(tag) + "_" + stamp);
            try { Directory.CreateDirectory(dir); } catch { }

            Transform cardRoot = FindCardRoot();
            Matrix4x4 rootW2L = cardRoot != null ? cardRoot.worldToLocalMatrix : Matrix4x4.identity;

            var fontTsv = new StringBuilder();
            fontTsv.Append("font\tfontNames\tfontSize\tascent\tlineHeight\tdynamic\tatlas\tatlasSize\tatlasPng\n");
            var charTsv = new StringBuilder();
            charTsv.Append("path\tfont\tch\tcode\tadvance\tminX\tmaxX\tminY\tmaxY\tglyphW\tglyphH\tuvBL\tuvTR\tsize\tstyle\n");
            var txtTsv = new StringBuilder();
            txtTsv.Append("path\tfont\ttmText\tfontSize\ttmCharSize\twidth\theight\tlineSpacing\talign\tanchor\toutline\toutlineSize\tboldSize\thasBold\tlineCount\ttextColor\trtt\tmatCount\tmats\tatlasSize\tbMin\tbMax\tlMin\tlMax\tlocalPos\tlocalScale\tlineWidths\n");
            var json = new StringBuilder(1 << 20);
            json.Append("{\n  \"tag\": ").Append(Q(tag)).Append(",\n  \"root\": ")
                .Append(Q(cardRoot != null ? PathOf(cardRoot) : "")).Append(",\n");
            if (cardRoot != null)
                json.Append("  \"rootWorld\": ").Append(M4(cardRoot.localToWorldMatrix)).Append(",\n");
            json.Append("  \"texts\": [\n");

            var seenTex = new Dictionary<string, string>();
            var seenFont = new HashSet<string>();
            var seenChars = new HashSet<string>();
            int savedTex = 0, n = 0;

            // v4.0：网格几何真值。Unity 6 的 Font 已经没有 ascent/descent/lineSpacing 的
            // 托管 API（全在 native），所以行盒模型只能从 **mesh 顶点** 反推：
            // 每个字符 4 个顶点 → 转卡体本地 → 按 y 聚类成行 → 给出每行的墨迹上下界。
            // 有了它就能把「UberText 节点原点」和「每行墨迹」直接对齐，
            // 不用再猜 MiddleCenter 的行盒公式。
            var geomTsv = new StringBuilder();
            geomTsv.Append("path\tnVerts\tnodeCardX\tnodeCardY\tnodeCardZ")
                   .Append("\ttmCardX\ttmCardY\ttmCardZ\ttmScaleX\ttmScaleY\tlineCount")
                   .Append("\tlines(xMin,xMax,yMin,yMax;...)\n");

            foreach (var mb in Resources.FindObjectsOfTypeAll<MonoBehaviour>())
            {
                if (mb == null || mb.GetType().Name != "UberText") continue;
                var go = mb.gameObject;
                if (go == null || !go.scene.IsValid() || !go.activeInHierarchy) continue;
                if (cardRoot != null && !go.transform.IsChildOf(cardRoot)) continue;

                TextMesh tm = null;
                foreach (Transform ch in go.transform)
                {
                    if (ch.name.StartsWith("UberText_RenderObject_"))
                    { tm = ch.GetComponent<TextMesh>(); if (tm != null) break; }
                }
                if (tm == null) continue;

                string path = PathOf(go.transform);
                Font font = tm.font;
                string fontName = font != null ? font.name : "";
                string fontNames = "";
                int fSize = 0, fAscent = 0, fLineHeight = 0;
                bool fDynamic = false;
                string atlasName = "", atlasSize = "", atlasPng = "";
                Texture atlas = null;
                if (font != null)
                {
                    try
                    {
                        var ff = typeof(Font).GetField("m_FontNames",
                            System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
                        if (ff != null)
                        {
                            var arr = ff.GetValue(font) as string[];
                            if (arr != null) fontNames = string.Join("|", arr);
                        }
                    }
                    catch { }
                    try { fSize = font.fontSize; } catch { }
                    try { fDynamic = font.dynamic; } catch { }
                    try
                    {
                        if (font.material != null) atlas = font.material.mainTexture;
                        if (atlas != null)
                        {
                            atlasName = atlas.name;
                            atlasSize = atlas.width + "x" + atlas.height;
                            atlasPng = SaveTexturePng(atlas, dir, seenTex, ref savedTex);
                        }
                    }
                    catch { }
                }

                string fkey = fontName + "#" + fSize;
                if (seenFont.Add(fkey))
                {
                    fontTsv.Append(Esc(fontName)).Append('\t').Append(Esc(fontNames)).Append('\t')
                        .Append(fSize).Append('\t').Append(fAscent).Append('\t').Append(fLineHeight)
                        .Append('\t').Append(fDynamic ? "1" : "0").Append('\t')
                        .Append(Esc(atlasName)).Append('\t').Append(Esc(atlasSize)).Append('\t')
                        .Append(Esc(atlasPng)).Append('\n');
                }

                var r = tm.GetComponent<Renderer>() ?? go.GetComponent<Renderer>();
                Material[] mats = r != null ? (r.sharedMaterials ?? new Material[0]) : new Material[0];
                var matSb = new StringBuilder();
                for (int i = 0; i < mats.Length; i++)
                {
                    if (i > 0) matSb.Append('|');
                    matSb.Append(mats[i] != null ? mats[i].name : "-");
                    if (mats[i] != null && i == 1)
                        matSb.Append("(bold)");
                }

                string tmText = tm.text ?? "";
                float unit = tm.characterSize * 0.1f;   // Unity TextMesh：1 字体像素 = characterSize*0.1 世界单位

                // ---- 逐字符 CharacterInfo（度量真值）
                var plainPerLine = new List<string>();
                var lineWidths = new List<float>();
                foreach (var rawLine in tmText.Replace("<br>", "\n").Split('\n'))
                {
                    string plain = StripMaterialTags(rawLine);
                    plainPerLine.Add(plain);
                    float w = 0f;
                    foreach (char c in plain)
                    {
                        if (c == '\r') continue;
                        CharacterInfo ci = new CharacterInfo();
                        bool ok = false;
                        try { ok = font != null && font.GetCharacterInfo(c, out ci, tm.fontSize, tm.fontStyle); }
                        catch { ok = false; }
                        if (!ok) continue;
                        // 本客户端是 Unity 6，CharacterInfo 只剩 index/uv/vert/width/size/style：
                        //    width = 前进量（float，单位=字号像素）
                        //    vert  = 字形框（相对基线，单位=字号像素）
                        //    uv    = 图集里的位置（0..1）
                        w += ci.width;
                        string ckey = path + "#" + ((int)c).ToString();
                        if (seenChars.Add(ckey))
                        {
                            Rect v = ci.vert, u = ci.uv;
                            charTsv.Append(Esc(path)).Append('\t').Append(Esc(fontName)).Append('\t')
                                .Append(Esc(c == '\t' ? "\\t" : c.ToString())).Append('\t').Append((int)c).Append('\t')
                                .Append(Fmt(ci.width)).Append('\t')
                                .Append(Fmt(v.x)).Append('\t').Append(Fmt(v.y)).Append('\t')
                                .Append(Fmt(v.width)).Append('\t').Append(Fmt(v.height)).Append('\t')
                                .Append(Fmt(u.x)).Append('\t').Append(Fmt(u.y)).Append('\t')
                                .Append(Fmt(u.width)).Append('\t').Append(Fmt(u.height)).Append('\t')
                                .Append(ci.size).Append('\t').Append(ci.style.ToString()).Append('\t')
                                .Append(atlasSize).Append('\t').Append(Fmt(ci.index)).Append('\n');
                        }
                    }
                    lineWidths.Add(w * unit);
                }

                Bounds b = r != null ? r.bounds : new Bounds();
                Bounds lb = new Bounds();
                try { lb = mb.GetType().GetMethod("GetTextBounds").Invoke(mb, null) is Bounds bb ? bb : new Bounds(); }
                catch { }
                Bounds llb = new Bounds();
                try { llb = mb.GetType().GetMethod("GetLocalBounds").Invoke(mb, null) is Bounds bb2 ? bb2 : new Bounds(); }
                catch { }

                Vector3 localPos = rootW2L.MultiplyPoint3x4(tm.transform.position);
                Vector3 localScale = tm.transform.lossyScale /
                                     (cardRoot != null ? Mathf.Max(1e-6f, cardRoot.lossyScale.x) : 1f);

                txtTsv.Append(Esc(path)).Append('\t').Append(Esc(fontName)).Append('\t')
                    .Append(Esc(tmText.Replace('\t', ' '))).Append('\t')
                    .Append(tm.fontSize).Append('\t').Append(Fmt(tm.characterSize)).Append('\t')
                    .Append(Fmt(ToFloat(Prop(mb, "Width")))).Append('\t').Append(Fmt(ToFloat(Prop(mb, "Height")))).Append('\t')
                    .Append(Fmt(ToFloat(Prop(mb, "LineSpacing")))).Append('\t')
                    .Append(ToStr(Prop(mb, "Alignment"))).Append('\t').Append(ToStr(Prop(mb, "Anchor"))).Append('\t')
                    .Append(ToBool(Prop(mb, "Outline")) ? "1" : "0").Append('\t')
                    .Append(Fmt(ToFloat(Prop(mb, "OutlineSize")))).Append('\t')
                    .Append(Fmt(ToFloat(Prop(mb, "BoldSize")))).Append('\t')
                    .Append(ToBool(Prop(mb, "HasBoldText")) ? "1" : "0").Append('\t')
                    .Append(ToInt(Prop(mb, "LineCount"))).Append('\t')
                    .Append(C4(ToColor(Prop(mb, "TextColor")))).Append('\t')
                    .Append(ToBool(Prop(mb, "RenderToTexture")) ? "1" : "0").Append('\t')
                    .Append(mats.Length).Append('\t').Append(Esc(matSb.ToString())).Append('\t')
                    .Append(Esc(atlasSize)).Append('\t')
                    .Append(V3(b.min)).Append('\t').Append(V3(b.max)).Append('\t')
                    .Append(V3(lb.min)).Append('\t').Append(V3(lb.max)).Append('\t')
                    .Append(V3(localPos)).Append('\t').Append(V3(localScale)).Append('\t')
                    .Append(string.Join(";", lineWidths.ConvertAll(x => Fmt(x)).ToArray())).Append('\n');

                json.Append(n > 0 ? ",\n" : "").Append("    {\n");
                json.Append("      \"path\": ").Append(Q(path)).Append(",\n");
                json.Append("      \"font\": ").Append(Q(fontName)).Append(",\n");
                json.Append("      \"fontNames\": ").Append(Q(fontNames)).Append(",\n");
                json.Append("      \"fontSize\": ").Append(fSize).Append(",\n");
                json.Append("      \"ascent\": ").Append(fAscent).Append(",\n");
                json.Append("      \"lineHeight\": ").Append(fLineHeight).Append(",\n");
                json.Append("      \"atlas\": { \"name\": ").Append(Q(atlasName))
                    .Append(", \"size\": ").Append(Q(atlasSize)).Append(", \"png\": ").Append(Q(atlasPng)).Append(" },\n");
                json.Append("      \"tmText\": ").Append(Q(tmText)).Append(",\n");
                json.Append("      \"lines\": [");
                for (int i = 0; i < plainPerLine.Count; i++)
                {
                    if (i > 0) json.Append(", ");
                    json.Append("{ \"text\": ").Append(Q(plainPerLine[i]))
                        .Append(", \"widthUnits\": ").Append(Fmt(lineWidths[i]))
                        .Append(", \"widthPx\": ").Append(Fmt(lineWidths[i] * 339.15f)).Append(" }");
                }
                json.Append("],\n");
                json.Append("      \"fontSizePx\": ").Append(tm.fontSize)
                    .Append(", \"charSize\": ").Append(Fmt(tm.characterSize))
                    .Append(", \"px2unit\": ").Append(Fmt(unit)).Append(",\n");
                json.Append("      \"boldSize\": ").Append(Fmt(ToFloat(Prop(mb, "BoldSize"))))
                    .Append(", \"hasBold\": ").Append(ToBool(Prop(mb, "HasBoldText")) ? "true" : "false")
                    .Append(", \"lineCount\": ").Append(ToInt(Prop(mb, "LineCount"))).Append(",\n");
                json.Append("      \"mats\": [");
                for (int i = 0; i < mats.Length; i++)
                {
                    var m = mats[i];
                    if (i > 0) json.Append(", ");
                    json.Append("{ \"i\": ").Append(i).Append(", \"name\": ").Append(Q(m != null ? m.name : ""))
                        .Append(", \"shader\": ").Append(Q(m != null && m.shader != null ? m.shader.name : ""))
                        .Append(", \"queue\": ").Append(m != null ? m.renderQueue : -1)
                        .Append(", \"color\": ").Append(C4Json(m != null && m.HasProperty("_Color") ? m.GetColor("_Color") : Color.clear))
                        .Append(", \"boldX\": ").Append(Fmt(m != null && m.HasProperty("_BoldOffsetX") ? m.GetFloat("_BoldOffsetX") : 0f))
                        .Append(", \"boldY\": ").Append(Fmt(m != null && m.HasProperty("_BoldOffsetY") ? m.GetFloat("_BoldOffsetY") : 0f))
                        .Append(", \"texelX\": ").Append(Fmt(m != null && m.HasProperty("_TexelSizeX") ? m.GetFloat("_TexelSizeX") : 0f))
                        .Append(", \"texelY\": ").Append(Fmt(m != null && m.HasProperty("_TexelSizeY") ? m.GetFloat("_TexelSizeY") : 0f))
                        .Append(", \"outlineX\": ").Append(Fmt(m != null && m.HasProperty("_OutlineOffsetX") ? m.GetFloat("_OutlineOffsetX") : 0f))
                        .Append(", \"outlineY\": ").Append(Fmt(m != null && m.HasProperty("_OutlineOffsetY") ? m.GetFloat("_OutlineOffsetY") : 0f))
                        .Append(", \"tex\": ").Append(Q(m != null && m.mainTexture != null ? m.mainTexture.name : ""))
                        .Append(" }");
                }
                json.Append("],\n");
                json.Append("      \"bounds\": { \"min\": ").Append(V3(b.min)).Append(", \"max\": ").Append(V3(b.max))
                    .Append(", \"localMin\": ").Append(V3(lb.min)).Append(", \"localMax\": ").Append(V3(lb.max)).Append(" },\n");
                json.Append("      \"localPos\": ").Append(V3(localPos))
                    .Append(", \"localScale\": ").Append(V3(localScale)).Append(",\n");
                json.Append("      \"world\": ").Append(M4(tm.transform.localToWorldMatrix)).Append(",\n");
                json.Append("      \"cardLocal\": ").Append(M4(rootW2L * tm.transform.localToWorldMatrix)).Append("\n    }");

                // ---- 网格几何（卡体本地单位）
                {
                    var mf = tm.GetComponent<MeshFilter>();
                    Mesh mesh = mf != null ? mf.sharedMesh : null;
                    int nv = (mesh != null) ? mesh.vertexCount : 0;
                    Matrix4x4 toCard = rootW2L * tm.transform.localToWorldMatrix;
                    Vector3 nodeCard = rootW2L.MultiplyPoint3x4(go.transform.position);
                    Vector3 tmCard = rootW2L.MultiplyPoint3x4(tm.transform.position);
                    Vector3 ts = tm.transform.lossyScale;
                    geomTsv.Append(Esc(path)).Append('\t').Append(nv)
                        .Append('\t').Append(Fmt(nodeCard.x)).Append('\t').Append(Fmt(nodeCard.y)).Append('\t').Append(Fmt(nodeCard.z))
                        .Append('\t').Append(Fmt(tmCard.x)).Append('\t').Append(Fmt(tmCard.y)).Append('\t').Append(Fmt(tmCard.z))
                        .Append('\t').Append(Fmt(ts.x)).Append('\t').Append(Fmt(ts.y));

                    var glyphs = new List<float[]>();
                    if (mesh != null && nv >= 8)
                    {
                        Vector3[] vs = mesh.vertices;
                        for (int gi = 0; gi + 3 < vs.Length; gi += 4)
                        {
                            float gx0 = float.MaxValue, gx1 = float.MinValue;
                            float gy0 = float.MaxValue, gy1 = float.MinValue;
                            for (int k = 0; k < 4; k++)
                            {
                                Vector3 p = toCard.MultiplyPoint3x4(vs[gi + k]);
                                gx0 = Mathf.Min(gx0, p.x); gx1 = Mathf.Max(gx1, p.x);
                                gy0 = Mathf.Min(gy0, p.y); gy1 = Mathf.Max(gy1, p.y);
                            }
                            glyphs.Add(new float[] { gx0, gx1, gy0, gy1 });
                        }
                        glyphs.Sort(delegate (float[] a, float[] b2)
                        { return ((a[2] + a[3]) * 0.5f).CompareTo((b2[2] + b2[3]) * 0.5f); });

                        float avgH = 0f;
                        foreach (var g in glyphs) avgH += (g[3] - g[2]);
                        avgH /= Mathf.Max(1, glyphs.Count);
                        float tol = avgH * 0.5f;

                        var rows = new List<List<float[]>>();
                        foreach (var g in glyphs)
                        {
                            float c = (g[2] + g[3]) * 0.5f;
                            if (rows.Count == 0) { rows.Add(new List<float[]> { g }); continue; }
                            var lastRow = rows[rows.Count - 1];
                            float lc = 0f;
                            foreach (var q in lastRow) lc += (q[2] + q[3]) * 0.5f;
                            lc /= lastRow.Count;
                            if (Mathf.Abs(c - lc) <= tol) lastRow.Add(g);
                            else rows.Add(new List<float[]> { g });
                        }
                        geomTsv.Append('\t').Append(rows.Count);
                        foreach (var row in rows)
                        {
                            float x0 = float.MaxValue, x1 = float.MinValue;
                            float y0 = float.MaxValue, y1 = float.MinValue;
                            foreach (var g in row)
                            {
                                x0 = Mathf.Min(x0, g[0]); x1 = Mathf.Max(x1, g[1]);
                                y0 = Mathf.Min(y0, g[2]); y1 = Mathf.Max(y1, g[3]);
                            }
                            geomTsv.Append('\t').Append(Fmt(x0)).Append(',').Append(Fmt(x1))
                                   .Append(',').Append(Fmt(y0)).Append(',').Append(Fmt(y1));
                        }
                    }
                    geomTsv.Append('\n');
                }
                n++;
            }

            json.Append("\n  ]\n}\n");
            File.WriteAllText(Path.Combine(dir, "texts.json"), json.ToString(), new UTF8Encoding(false));
            File.WriteAllText(Path.Combine(dir, "fonts.tsv"), fontTsv.ToString(), new UTF8Encoding(false));
            File.WriteAllText(Path.Combine(dir, "chars.tsv"), charTsv.ToString(), new UTF8Encoding(false));
            File.WriteAllText(Path.Combine(dir, "texts.tsv"), txtTsv.ToString(), new UTF8Encoding(false));
            File.WriteAllText(Path.Combine(dir, "geom.tsv"), geomTsv.ToString(), new UTF8Encoding(false));
            Logger.LogInfo("[RenderDump] fontdump wrote " + n + " texts, " + seenChars.Count + " char metrics, "
                           + savedTex + " atlases -> " + dir);
            StartCoroutine(ShotRoutine(tag + "_fontsame"));
        }

        private static string StripMaterialTags(string s)
        {
            if (string.IsNullOrEmpty(s) || s.IndexOf('<') < 0) return s;
            var sb = new StringBuilder(s.Length);
            bool inTag = false;
            foreach (char c in s)
            {
                if (c == '<') { inTag = true; continue; }
                if (c == '>') { if (inTag) { inTag = false; continue; } }
                if (!inTag) sb.Append(c);
            }
            return sb.ToString();
        }

        private string SaveTexturePng(Texture tex, string dir, Dictionary<string, string> seen, ref int saved)
        {
            try
            {
                string key = tex.name + "_" + tex.width + "x" + tex.height;
                if (seen.TryGetValue(key, out var known)) return known;
                string safe = Sanitize(tex.name);
                if (string.IsNullOrEmpty(safe)) safe = "tex";
                if (safe.Length > 60) safe = safe.Substring(0, 60);
                string file = Path.Combine(dir, safe + "_" + tex.width + "x" + tex.height + ".png");

                var rt = tex as RenderTexture;
                Texture2D readable = null;
                RenderTexture tmp = null;
                var prev = RenderTexture.active;
                try
                {
                    if (rt != null)
                    {
                        if (!rt.IsCreated()) return "";
                        RenderTexture.active = rt;
                        readable = new Texture2D(rt.width, rt.height, TextureFormat.RGBA32, false);
                        readable.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0);
                        readable.Apply();
                    }
                    else
                    {
                        tmp = RenderTexture.GetTemporary(tex.width, tex.height, 0, RenderTextureFormat.ARGB32);
                        Graphics.Blit(tex, tmp, (Material)null);
                        RenderTexture.active = tmp;
                        readable = new Texture2D(tex.width, tex.height, TextureFormat.RGBA32, false);
                        readable.ReadPixels(new Rect(0, 0, tex.width, tex.height), 0, 0);
                        readable.Apply();
                    }
                }
                finally
                {
                    RenderTexture.active = prev;
                    if (tmp != null) RenderTexture.ReleaseTemporary(tmp);
                }

                File.WriteAllBytes(file, readable.EncodeToPNG());
                UnityEngine.Object.Destroy(readable);
                saved++;
                string fn = Path.GetFileName(file);
                seen[key] = fn;
                return fn;
            }
            catch (Exception e)
            {
                Logger.LogError("[RenderDump] SaveTexturePng failed: " + e.Message);
                return "";
            }
        }

        private static object Prop(object o, string name)
        {
            if (o == null) return null;
            var t = o.GetType();
            var p = t.GetProperty(name, System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance);
            if (p != null && p.CanRead) { try { return p.GetValue(o); } catch { } }
            foreach (var fn in new[] { name, "m_" + name })
            {
                var f = t.GetField(fn, System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
                if (f != null) { try { return f.GetValue(o); } catch { } }
            }
            return null;
        }

        // ---------------------------------------------------------------- 文字单拍（v3.6）
        // 每段文字单独用一台正交相机拍到 PNG：字高/字距/描边宽度都能在像素上直接量，
        // 不依赖 renderer.bounds（TextMesh 没有 MeshFilter，点数据拿不到）。
        // 用法：cmd.txt 写 textshot
        private IEnumerator TextShotRoutine(string tag)
        {
            yield return new WaitForEndOfFrame();
            string stamp = DateTime.Now.ToString("HHmmss");
            string dir = Path.Combine(OUT_ROOT, "textshot_" + Sanitize(tag) + "_" + stamp);
            try { Directory.CreateDirectory(dir); } catch { }
            Transform cardRoot = FindCardRoot();
            var sb = new StringBuilder();
            sb.Append("path\ttext\tcharSize\ttmCharSize\torthoSize\tpxPerUnit\tpng\n");

            var tmpCamGo = new GameObject("RenderDump_TextCam");
            var cam = tmpCamGo.AddComponent<Camera>();
            cam.enabled = false;
            cam.orthographic = true;
            cam.clearFlags = CameraClearFlags.SolidColor;
            cam.backgroundColor = new Color(0f, 0f, 0f, 0f);
            cam.nearClipPlane = 0.01f;
            cam.farClipPlane = 100f;

            int shot = 0;
            foreach (var mb in Resources.FindObjectsOfTypeAll<MonoBehaviour>())
            {
                if (mb == null || mb.GetType().Name != "UberText") continue;
                var go = mb.gameObject;
                if (go == null || !go.scene.IsValid() || !go.activeInHierarchy) continue;
                if (cardRoot != null && !go.transform.IsChildOf(cardRoot)) continue;
                string text = Prop(mb, "Text") as string ?? "";
                if (string.IsNullOrEmpty(text)) continue;

                TextMesh tm = null;
                foreach (Transform ch in go.transform)
                {
                    if (ch.name.StartsWith("UberText_RenderObject_"))
                    { tm = ch.GetComponent<TextMesh>(); if (tm != null) break; }
                }
                if (tm == null) continue;
                var r = tm.GetComponent<Renderer>();
                if (r == null) continue;

                string safeName = Sanitize(go.name);
                if (safeName.Length > 40) safeName = safeName.Substring(0, 40);
                string png = "shot_" + shot.ToString("00") + "_" + safeName + ".png";
                float ortho = 0f, ppu = 0f;
                try
                {
                    var t = tm.transform;
                    // 文字平面：local +z 是法线，local y 是行方向
                    Vector3 n = t.forward;
                    Vector3 up = t.up;
                    Vector3 right = t.right;
                    Bounds b = r.bounds;
                    float maxX = 0.001f, maxY = 0.001f;
                    for (int i = 0; i < 8; i++)
                    {
                        Vector3 c = new Vector3(
                            (i & 1) == 0 ? b.min.x : b.max.x,
                            (i & 2) == 0 ? b.min.y : b.max.y,
                            (i & 4) == 0 ? b.min.z : b.max.z);
                        Vector3 rel = c - b.center;
                        maxX = Mathf.Max(maxX, Mathf.Abs(Vector3.Dot(rel, right)));
                        maxY = Mathf.Max(maxY, Mathf.Abs(Vector3.Dot(rel, up)));
                    }
                    ortho = Mathf.Max(maxY * 1.15f, maxX * 1.15f * (float)cam.aspect);
                    if (ortho < 0.001f) ortho = 0.001f;

                    const int RES = 512;
                    cam.orthographicSize = ortho;
                    cam.aspect = 1f;
                    // 只拍这一段文字：卡牌所有物件挤在同一 layer，直接按 tm 的 layer 做
                    // cullingMask 会把整张卡都拍进来（v3.6 第一版的 bug，抓出来是整块卡面）。
                    // 做法：临时把文字所在的 GameObject 挪到一个隔离 layer，拍完还原。
                    const int TMP_LAYER = 29;
                    int oldLayer = tm.gameObject.layer;
                    tm.gameObject.layer = TMP_LAYER;
                    cam.cullingMask = 1 << TMP_LAYER;
                    cam.transform.position = b.center - n * 20f;
                    cam.transform.rotation = Quaternion.LookRotation(n, up);

                    var rt = RenderTexture.GetTemporary(RES, RES, 24, RenderTextureFormat.ARGB32);
                    cam.targetTexture = rt;
                    cam.Render();
                    cam.targetTexture = null;
                    tm.gameObject.layer = oldLayer;

                    var prev = RenderTexture.active;
                    RenderTexture.active = rt;
                    var tex = new Texture2D(RES, RES, TextureFormat.RGBA32, false);
                    tex.ReadPixels(new Rect(0, 0, RES, RES), 0, 0);
                    tex.Apply();
                    RenderTexture.active = prev;
                    RenderTexture.ReleaseTemporary(rt);

                    File.WriteAllBytes(Path.Combine(dir, png), tex.EncodeToPNG());
                    UnityEngine.Object.Destroy(tex);
                    ppu = RES / (2f * ortho);
                    shot++;
                }
                catch (Exception e)
                {
                    Logger.LogError("[RenderDump] textshot " + go.name + " failed: " + e.Message);
                    png = "";
                }

                sb.Append(PathOf(go.transform)).Append('\t')
                  .Append((text ?? "").Replace('\t', ' ').Replace("\n", "\\n")).Append('\t')
                  .Append(Fmt(ToFloat(Prop(mb, "CharacterSize")))).Append('\t')
                  .Append(Fmt(tm.characterSize)).Append('\t')
                  .Append(Fmt(ortho)).Append('\t').Append(Fmt(ppu)).Append('\t')
                  .Append(png).Append('\n');
            }

            UnityEngine.Object.Destroy(tmpCamGo);
            File.WriteAllText(Path.Combine(dir, "shots.tsv"), sb.ToString(), new UTF8Encoding(false));
            Logger.LogInfo("[RenderDump] textshot wrote " + shot + " images -> " + dir);
        }

        private static int ToInt(object o) { try { return Convert.ToInt32(o, CultureInfo.InvariantCulture); } catch { return 0; } }
        private static float ToFloat(object o) { try { return Convert.ToSingle(o, CultureInfo.InvariantCulture); } catch { return 0f; } }
        private static bool ToBool(object o) { try { return Convert.ToBoolean(o); } catch { return false; } }
        private static string ToStr(object o) { return o == null ? "" : o.ToString(); }
        private static Color ToColor(object o) { return o is Color c ? c : Color.clear; }
        private static string C4(Color c) { return Fmt(c.r) + "," + Fmt(c.g) + "," + Fmt(c.b) + "," + Fmt(c.a); }
        private static string C4Json(Color c) { return "[" + C4(c) + "]"; }

        private static List<Renderer> CollectRenderers()
        {
            var list = new List<Renderer>();
            var all = Resources.FindObjectsOfTypeAll<Renderer>();
            foreach (var r in all)
            {
                if (r == null) continue;
                var go = r.gameObject;
                if (go == null || !go.scene.IsValid()) continue; // 滤掉未实例化的 prefab 资源
                list.Add(r);
                if (list.Count >= MAX_RENDERERS) break;
            }
            list.Sort((a, b) => string.CompareOrdinal(PathOf(a.transform), PathOf(b.transform)));
            return list;
        }

        private static Transform FindCardRoot()
        {
            Transform best = null;
            int bestCount = 0;
            foreach (var t in Resources.FindObjectsOfTypeAll<Transform>())
            {
                if (t == null || !t.gameObject.scene.IsValid()) continue;
                if (!t.gameObject.activeInHierarchy) continue;
                string n = t.name;
                // CurrentBigActor 是收藏/详情里真正显示的那张大卡，优先当作根。
                bool hit = n == "CurrentBigActor" || n.StartsWith("Card_") || n.StartsWith("AbilityCard") || n.StartsWith("HandCard");
                if (!hit) continue;
                int c = t.GetComponentsInChildren<Renderer>(true).Length;
                if (n == "CurrentBigActor") c += 5000;   // 大卡永远优先
                if (c > bestCount) { bestCount = c; best = t; }
            }
            return bestCount >= 8 ? best : null;
        }

        // ---------------------------------------------------------------- 层级 dump
        // 用法：cmd.txt 写 treedump
        // 为什么需要：卡名/种族条在大卡上抓不到 UberText（fontdump 的 6 条里没有 Name/Race），
        // 得先看清卡体层级里每个节点到底挂了什么组件、是否 active。
        private IEnumerator TreeDumpRoutine(string tag)
        {
            yield return new WaitForEndOfFrame();
            string stamp = DateTime.Now.ToString("HHmmss");
            string dir = Path.Combine(OUT_ROOT, "tree_" + Sanitize(tag) + "_" + stamp);
            try { Directory.CreateDirectory(dir); } catch { }
            Transform cardRoot = FindCardRoot();
            var sb = new StringBuilder();
            sb.Append("path\tdepth\tactive\tselfActive\tcomponents\n");
            int n = 0;
            if (cardRoot != null)
            {
                var stack = new Stack<Transform>();
                stack.Push(cardRoot);
                while (stack.Count > 0)
                {
                    Transform t = stack.Pop();
                    var comps = new List<string>();
                    foreach (var c in t.GetComponents<Component>())
                    {
                        if (c == null) { comps.Add("<null>"); continue; }
                        string cn = c.GetType().Name;
                        var rr = c as Renderer;
                        if (rr != null)
                            cn += "[" + (rr.sharedMaterial != null ? rr.sharedMaterial.name : "-") + "]";
                        var tmx = c as TextMesh;
                        if (tmx != null)
                            cn += "[text=" + (tmx.text ?? "").Replace("\n", "\\n")
                                + ",cs=" + tmx.characterSize
                                + ",anchor=" + tmx.anchor
                                + ",align=" + tmx.alignment
                                + ",font=" + (tmx.font != null ? tmx.font.name : "-")
                                + ",fs=" + (tmx.font != null ? tmx.font.fontSize : 0) + "]";
                        var mf = c as MeshFilter;
                        if (mf != null)
                            cn += "[" + (mf.sharedMesh != null ? mf.sharedMesh.name : "-") + "]";
                        comps.Add(cn);
                    }
                    string pth = PathOf(t);
                    sb.Append(Esc(pth)).Append('\t').Append(pth.Split('/').Length)
                      .Append('\t').Append(t.gameObject.activeInHierarchy ? "1" : "0")
                      .Append('\t').Append(t.gameObject.activeSelf ? "1" : "0")
                      .Append('\t').Append(Esc(string.Join(" | ", comps))).Append('\n');
                    n++;
                    for (int i = 0; i < t.childCount; i++) stack.Push(t.GetChild(i));
                }
            }
            File.WriteAllText(Path.Combine(dir, "tree.tsv"), sb.ToString(), new UTF8Encoding(false));
            Logger.LogInfo("[RenderDump] treedump wrote " + n + " nodes -> " + dir);
        }

        private static void AppendRenderer(StringBuilder json, StringBuilder tsv, Renderer r, bool inCard)
        {
            Transform tr = r.transform;
            Material[] mats = r.sharedMaterials ?? new Material[0];
            Mesh mesh = null;
            var smr = r as SkinnedMeshRenderer;
            if (smr != null) mesh = smr.sharedMesh;
            else
            {
                var mf = r.GetComponent<MeshFilter>();
                if (mf != null) mesh = mf.sharedMesh;
            }

            Bounds b = r.bounds;
            Camera cam = Camera.main;

            json.Append("    {\n");
            json.Append("      \"inCard\": ").Append(inCard ? "true" : "false").Append(",\n");
            json.Append("      \"path\": \"").Append(Esc(PathOf(tr))).Append("\",\n");
            json.Append("      \"name\": \"").Append(Esc(r.name)).Append("\",\n");
            json.Append("      \"type\": \"").Append(r.GetType().Name).Append("\",\n");
            json.Append("      \"enabled\": ").Append(r.enabled ? "true" : "false").Append(",\n");
            json.Append("      \"isVisible\": ").Append(r.isVisible ? "true" : "false").Append(",\n");
            json.Append("      \"activeInHierarchy\": ").Append(r.gameObject.activeInHierarchy ? "true" : "false").Append(",\n");
            json.Append("      \"layer\": ").Append(r.gameObject.layer).Append(",\n");
            json.Append("      \"sortingLayer\": \"").Append(Esc(r.sortingLayerName)).Append("\",\n");
            json.Append("      \"sortingOrder\": ").Append(r.sortingOrder).Append(",\n");
            json.Append("      \"instanceId\": ").Append(r.GetInstanceID()).Append(",\n");
            json.Append("      \"bounds\": { \"c\": ").Append(V3(b.center)).Append(", \"s\": ").Append(V3(b.size)).Append(" },\n");
            json.Append("      \"worldMatrix\": ").Append(M4(tr.localToWorldMatrix)).Append(",\n");
            json.Append("      \"lossyScale\": ").Append(V3(tr.lossyScale)).Append(",\n");
            json.Append("      \"screenRect\": \"").Append(Esc(ScreenRect(b, cam, tr))).Append("\",\n");

            // 网格
            json.Append("      \"mesh\": ");
            if (mesh == null) json.Append("null,\n");
            else
            {
                json.Append("{ \"name\": \"").Append(Esc(mesh.name)).Append("\", \"verts\": ").Append(mesh.vertexCount)
                    .Append(", \"subMeshes\": ").Append(mesh.subMeshCount)
                    .Append(", \"boundsC\": ").Append(V3(mesh.bounds.center))
                    .Append(", \"boundsS\": ").Append(V3(mesh.bounds.size))
                    .Append(", \"topo\": [");
                for (int s = 0; s < mesh.subMeshCount; s++)
                {
                    if (s > 0) json.Append(",");
                    uint idx = 0;
                    try { idx = mesh.GetIndexCount(s); } catch { }
                    json.Append("{ \"topology\": \"").Append(mesh.GetTopology(s)).Append("\", \"indices\": ").Append(idx).Append(" }");
                }
                json.Append("] },\n");
            }

            // 动画（宝石/缎带带 Animation，静止姿态可能≠显示姿态）
            AppendAnimation(json, tr);

            // 材质
            json.Append("      \"materials\": [\n");
            for (int i = 0; i < mats.Length; i++)
            {
                if (i > 0) json.Append(",\n");
                AppendMaterial(json, mats[i], i, r);
            }
            json.Append("\n      ]\n");

            json.Append("    }");

            // tsv 摘要
            Material m0 = mats.Length > 0 ? mats[0] : null;
            tsv.Append(inCard ? "1" : "0").Append('\t')
               .Append(r.enabled ? "1" : "0").Append('\t')
               .Append(r.isVisible ? "1" : "0").Append('\t')
               .Append(r.GetInstanceID()).Append('\t')
               .Append(PathOf(tr)).Append('\t')
               .Append(m0 != null && m0.shader != null ? m0.shader.name : "-").Append('\t')
               .Append(m0 != null && m0.shader != null ? m0.shader.renderQueue : -1).Append('\t')
               .Append(m0 != null ? m0.renderQueue : -1).Append('\t')
               .Append(r.sortingOrder).Append('\t')
               .Append(mats.Length).Append('\t')
               .Append(mesh != null ? mesh.subMeshCount : 0).Append('\t')
               .Append(mesh != null ? mesh.vertexCount : 0).Append('\t')
               .Append(TexList(mats)).Append('\t')
               .Append(ScreenRect(b, cam, tr)).Append('\n');
        }

        private static void AppendAnimation(StringBuilder json, Transform tr)
        {
            json.Append("      \"anim\": ");
            var comps = tr.GetComponents<Component>();
            bool any = false;
            var sb = new StringBuilder();
            sb.Append("{ ");
            foreach (var c in comps)
            {
                if (c == null) continue;
                var anim = c as Animation;
                if (anim != null)
                {
                    sb.Append("\"Animation\": [");
                    int n = 0;
                    foreach (AnimationState st in anim)
                    {
                        if (n++ > 0) sb.Append(",");
                        sb.Append("\"").Append(Esc(st.name)).Append("\"");
                    }
                    sb.Append("], ");
                    any = true;
                }
                var at = c as Animator;
                if (at != null)
                {
                    sb.Append("\"Animator\": { \"controller\": \"")
                      .Append(Esc(at.runtimeAnimatorController != null ? at.runtimeAnimatorController.name : ""))
                      .Append("\", \"speed\": ").Append(at.speed.ToString("R", CultureInfo.InvariantCulture)).Append(" }, ");
                    any = true;
                }
            }
            sb.Append("\"present\": ").Append(any ? "true" : "false").Append(" }");
            json.Append(sb).Append(",\n");
        }

        private static void AppendMaterial(StringBuilder json, Material m, int slot, Renderer owner)
        {
            if (m == null) { json.Append("        { \"slot\": ").Append(slot).Append(", \"null\": true }"); return; }

            Shader sh = m.shader;
            json.Append("        {\n");
            json.Append("          \"slot\": ").Append(slot).Append(",\n");
            json.Append("          \"name\": \"").Append(Esc(m.name)).Append("\",\n");
            json.Append("          \"shader\": \"").Append(Esc(sh != null ? sh.name : "")).Append("\",\n");
            json.Append("          \"shaderQueue\": ").Append(sh != null ? sh.renderQueue : -1).Append(",\n");
            json.Append("          \"materialQueue\": ").Append(m.renderQueue).Append(",\n");
            json.Append("          \"renderTypeTag\": \"").Append(Esc(m.GetTag("RenderType", true, ""))).Append("\",\n");
            json.Append("          \"queueTag\": \"").Append(Esc(m.GetTag("Queue", true, ""))).Append("\",\n");
            json.Append("          \"passCount\": ").Append(sh != null ? sh.passCount : 0).Append(",\n");

            // keywords（Unity 各版本属性名不同，走反射保证编译通过）
            json.Append("          \"keywords\": [");
            var kws = GetKeywords(m);
            for (int i = 0; i < kws.Count; i++) { if (i > 0) json.Append(","); json.Append("\"").Append(Esc(kws[i])).Append("\""); }
            json.Append("],\n");

            // 关键混合状态属性（HS 自研 shader 通常以 _SrcBlend/_DstBlend/_ZWrite 等暴露）
            json.Append("          \"blendHints\": {");
            string[] hints = new string[] { "_SrcBlend", "_DstBlend", "_SrcBlendAlpha", "_DstBlendAlpha",
                "_ZWrite", "_ZTest", "_Cull", "_AlphaClip", "_Cutoff", "_ColorMask", "_BlendOp", "_Stencil", "_StencilRef" };
            bool first = true;
            foreach (var h in hints)
            {
                if (!m.HasProperty(h)) continue;
                if (!first) json.Append(",");
                first = false;
                json.Append("\"").Append(h).Append("\": ").Append(Fmt(m.GetFloat(h)));
            }
            json.Append("},\n");

            // 全量属性
            json.Append("          \"props\": {");
            if (sh != null)
            {
                int n = sh.GetPropertyCount();
                first = true;
                for (int i = 0; i < n; i++)
                {
                    string pn;
                    ShaderPropertyType pt;
                    try { pn = sh.GetPropertyName(i); pt = sh.GetPropertyType(i); }
                    catch { continue; }
                    if (string.IsNullOrEmpty(pn)) continue;
                    if (!first) json.Append(",");
                    first = false;
                    json.Append("\"").Append(Esc(pn)).Append("\": ");
                    try
                    {
                        switch (pt)
                        {
                            case ShaderPropertyType.Color:
                                { Color c = m.GetColor(pn); json.Append(Q("c(" + Fmt(c.r) + "," + Fmt(c.g) + "," + Fmt(c.b) + "," + Fmt(c.a) + ")")); break; }
                            case ShaderPropertyType.Vector:
                                { Vector4 v = m.GetVector(pn); json.Append(Q("v(" + Fmt(v.x) + "," + Fmt(v.y) + "," + Fmt(v.z) + "," + Fmt(v.w) + ")")); break; }
                            case ShaderPropertyType.Float:
                                json.Append(Fmt(m.GetFloat(pn))); break;
                            case ShaderPropertyType.Range:
                                json.Append(Fmt(m.GetFloat(pn))); break;
                            case ShaderPropertyType.Int:
                                json.Append(GetIntSafe(m, pn)); break;
                            case ShaderPropertyType.Texture:
                                json.Append(Q(TexDesc(m.GetTexture(pn)))); break;
                            default:
                                json.Append(Q("?")); break;
                        }
                    }
                    catch (Exception e) { json.Append(Q("err:" + e.GetType().Name)); }
                }
            }
            json.Append("}\n");
            json.Append("        }");
        }

        // ---------------------------------------------------------------- 相机 / 质量

        private void ScanCameras(string when)
        {
            try
            {
                var cams = Camera.allCameras;
                Logger.LogInfo("[RenderDump] cameras(" + when + "): " + cams.Length);
                foreach (var c in cams)
                {
                    Logger.LogInfo(string.Format(CultureInfo.InvariantCulture,
                        "[RenderDump]   cam '{0}' depth={1} ortho={2} size={3} fov={4} at={5}",
                        c.name, c.depth, c.orthographic, c.orthographicSize, c.fieldOfView, c.transform.position));
                }
            }
            catch (Exception e) { Logger.LogError(e); }
        }

        private static void AppendCameras(StringBuilder json)
        {
            json.Append("  \"cameras\": [\n");
            var cams = Camera.allCameras;
            for (int i = 0; i < cams.Length; i++)
            {
                var c = cams[i];
                if (i > 0) json.Append(",\n");
                json.Append("    { \"name\": \"").Append(Esc(c.name)).Append("\", \"depth\": ").Append(Fmt(c.depth))
                    .Append(", \"ortho\": ").Append(c.orthographic ? "true" : "false")
                    .Append(", \"orthoSize\": ").Append(Fmt(c.orthographicSize))
                    .Append(", \"fov\": ").Append(Fmt(c.fieldOfView))
                    .Append(", \"near\": ").Append(Fmt(c.nearClipPlane))
                    .Append(", \"far\": ").Append(Fmt(c.farClipPlane))
                    .Append(", \"clearFlags\": \"").Append(c.clearFlags).Append("\"")
                    .Append(", \"pixelRect\": \"").Append(c.pixelWidth).Append("x").Append(c.pixelHeight).Append("\"")
                    .Append(", \"pos\": ").Append(V3(c.transform.position))
                    .Append(", \"rot\": ").Append(V3(c.transform.eulerAngles))
                    .Append(", \"main\": ").Append(c == Camera.main ? "true" : "false")
                    .Append(" }");
            }
            json.Append("\n  ],\n");
        }

        private static void AppendQuality(StringBuilder json)
        {
            json.Append("  \"quality\": { \"pixelLightCount\": ").Append(QualitySettings.pixelLightCount)
                .Append(", \"antiAliasing\": ").Append(QualitySettings.antiAliasing)
                .Append(", \"shadows\": ").Append((int)QualitySettings.shadows)
                .Append(", \"activeColorSpace\": \"").Append(QualitySettings.activeColorSpace).Append("\"")
                .Append(" },\n");
        }

        // ---------------------------------------------------------------- 工具

        private static List<string> GetKeywords(Material m)
        {
            var res = new List<string>();
            try
            {
                var p = typeof(Material).GetProperty("shaderKeywords");
                if (p != null)
                {
                    var arr = p.GetValue(m, null) as string[];
                    if (arr != null) res.AddRange(arr);
                }
                else
                {
                    var p2 = typeof(Material).GetProperty("localKeywords");
                    if (p2 != null)
                    {
                        var arr = p2.GetValue(m, null) as string[];
                        if (arr != null) res.AddRange(arr);
                    }
                }
            }
            catch { }
            return res;
        }

        private static int GetIntSafe(Material m, string pn)
        {
            try
            {
                var mi = typeof(Material).GetMethod("GetInt", new Type[] { typeof(string) });
                if (mi != null) return (int)mi.Invoke(m, new object[] { pn });
            }
            catch { }
            try { return (int)m.GetFloat(pn); } catch { }
            return 0;
        }

        private static string TexDesc(Texture t)
        {
            if (t == null) return "null";
            var t2 = t as Texture2D;
            if (t2 != null) return t2.name + "(" + t2.width + "x" + t2.height + "," + t2.format + ")";
            var rt = t as RenderTexture;
            if (rt != null) return rt.name + "(RT " + rt.width + "x" + rt.height + ")";
            return t.name + "(" + t.GetType().Name + ")";
        }

        private static string TexList(Material[] mats)
        {
            var sb = new StringBuilder();
            foreach (var m in mats)
            {
                if (m == null) { sb.Append("-;"); continue; }
                Texture t = m.HasProperty("_MainTex") ? m.GetTexture("_MainTex") : m.mainTexture;
                sb.Append(TexDesc(t)).Append(';');
            }
            return sb.ToString().TrimEnd(';');
        }

        private static string ScreenRect(Bounds b, Camera cam, Transform tr)
        {
            if (cam == null) return "-";
            Vector3 c = b.center, s = b.size;
            float minX = float.MaxValue, minY = float.MaxValue, maxX = float.MinValue, maxY = float.MinValue;
            for (int i = 0; i < 8; i++)
            {
                var p = new Vector3(
                    c.x + ((i & 1) == 0 ? -0.5f : 0.5f) * s.x,
                    c.y + ((i & 2) == 0 ? -0.5f : 0.5f) * s.y,
                    c.z + ((i & 4) == 0 ? -0.5f : 0.5f) * s.z);
                Vector3 sp = cam.WorldToScreenPoint(p);
                // WorldToScreenPoint 的原点在左下，截图（ReadPixels/PNG）原点在左上，
                // 这里统一翻成左上原点，免得后面裁图坐标又要手动减一次屏幕高。
                sp.y = Screen.height - sp.y;
                if (sp.x < minX) minX = sp.x;
                if (sp.y < minY) minY = sp.y;
                if (sp.x > maxX) maxX = sp.x;
                if (sp.y > maxY) maxY = sp.y;
            }
            return string.Format(CultureInfo.InvariantCulture, "[{0:0.#},{1:0.#} .. {2:0.#},{3:0.#}] {4:0.#}x{5:0.#}",
                minX, minY, maxX, maxY, maxX - minX, maxY - minY);
        }

        private static string PathOf(Transform t)
        {
            if (t == null) return "";
            var sb = new StringBuilder(t.name);
            var p = t.parent;
            int guard = 0;
            while (p != null && guard++ < 64) { sb.Insert(0, p.name + "/"); p = p.parent; }
            return sb.ToString();
        }

        private static string V3(Vector3 v)
        {
            return "[" + Fmt(v.x) + ", " + Fmt(v.y) + ", " + Fmt(v.z) + "]";
        }

        private static string M4(Matrix4x4 m)
        {
            var sb = new StringBuilder("[");
            for (int r = 0; r < 4; r++)
            {
                if (r > 0) sb.Append(", ");
                sb.Append("[");
                for (int c = 0; c < 4; c++)
                {
                    if (c > 0) sb.Append(", ");
                    sb.Append(Fmt(m[r, c]));
                }
                sb.Append("]");
            }
            sb.Append("]");
            return sb.ToString();
        }

        private static string Fmt(float f)
        {
            if (float.IsNaN(f)) return "NaN";
            if (float.IsInfinity(f)) return f > 0 ? "Inf" : "-Inf";
            return f.ToString("R", CultureInfo.InvariantCulture);
        }

        private static string Q(string s) { return "\"" + Esc(s) + "\""; }

        private static string Esc(string s)
        {
            if (string.IsNullOrEmpty(s)) return "";
            var sb = new StringBuilder(s.Length + 8);
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 0x20) sb.Append("\\u").Append(((int)c).ToString("x4"));
                        else sb.Append(c);
                        break;
                }
            }
            return sb.ToString();
        }

        private static string Sanitize(string s)
        {
            if (string.IsNullOrEmpty(s)) return "x";
            var sb = new StringBuilder(s.Length);
            foreach (char c in s)
            {
                if (char.IsLetterOrDigit(c) || c == '_' || c == '-') sb.Append(c);
                else sb.Append('_');
            }
            return sb.ToString();
        }
    }
}
