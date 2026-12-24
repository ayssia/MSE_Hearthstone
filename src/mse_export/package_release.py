"""Build a clean, standalone Windows x64 release package for MSE HearthstoneV2.

Bundles ONLY strictly necessary runtime files:
    - magicseteditor.exe + exact transitive non-system DLL closure
    - fonts/    (BelweNumbers.ttf, BlizzardGlobal.ttf, 文鼎中隶.ttf)
    - resource/ (MSE UI icons & cursors, minus win32_res.rc)
    - data/     (HearthstoneV2.mse-game, HearthstoneV2-cos.mse-style, chs.mse-locale, en.mse-locale)
    - 示例套牌_全卡型展示.mse-set (zipped showcase set covering all 6 types + accessories)
    - 使用说明.txt

Verifies standalone execution under a stripped Windows-only PATH (no MSYS2) before zipping.

Usage:
    python src/mse_export/package_release.py
    python src/mse_export/package_release.py --version v2.0
"""
import argparse
import os
import re
import shutil
import subprocess
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUILD_DIR = os.path.join(ROOT, "build_mse_static")
SHOWCASE_SRC = os.path.join(ROOT, "mse_test", "v2_showcase.mse-set")
OBJDUMP = r"C:\msys64\clang64\bin\llvm-objdump.exe"

KEEP_DATA_PACKAGES = [
    "HearthstoneV2.mse-game",
    "HearthstoneV2-cos.mse-style",
    "chs.mse-locale",
    "en.mse-locale",
]

README_TXT = """================================================================
  MSE 炉石传说客户端精确制卡模板 (HearthstoneV2) 使用说明
================================================================

本工具为绿色免安装版，基于定制版 Magic Set Editor 2.6.4 与
CardmonyOS 官方图层，结合炉石传说客户端 3D 网格与排版真值打造。

【一、快速开始】
1. 解压整个文件夹到任意路径后，直接双击 magicseteditor.exe 启动。
   （首次启动默认即为简体中文界面，内置客户端真值字体，无需额外安装字体。）
2. 可直接“打开套牌”加载同目录下的《示例套牌_全卡型展示.mse-set》，
   或点击“新建套牌”选择 HearthstoneV2 -> HearthstoneV2 客户端精确版 (1:√2)。

【二、卡面交互点击区域一览】
- 卡图窗口（双击）　　：选择并裁切卡牌插画
- 牌框空白边框（单击）：切换 6 大卡型（随从/法术/武器/地标/英雄/英雄技能）与 12 职业
- 卡名条（单击）　　　：直接输入卡名（自动贴合客户端真实 3D 弯曲/平直网格）
- 说明框（单击）　　　：输入卡牌描述（自动按客户端禁则、0.95 阶梯缩字与双角挡块换行）
- 左上/左下/右下宝石　：编辑法力值、攻击力、生命值/耐久度/护甲值（留空则自动隐藏对应宝石）
- 底部种族/派系栏　　 ：输入随从种族或法术派系；随从卡按回车输入第二行自动切换双种族框
- 正中稀有度宝石　　　：切换 免费 / 普通 / 稀有 / 史诗 / 传说
- 顶部正中龙框区　　　：切换传说金龙框（自动 / 显示 / 隐藏）
- 左侧法力下方（上→下）：
    1) 关键词徽标（可交易 / 锻造 / 备战）
    2) 死亡骑士符文（1~3 枚全 19 种规范组合）
    3) 阵营徽标（污手党 / 暗金教 / 玉莲帮 / 星灵 / 人类 / 异虫）
- 右侧边框（上→下）：
    1) 双职业第二职业（自动左右拼接双职业牌框）
    2) 多职业右侧丝带（自动 / 显示 / 隐藏）
    3) 拓展包水印（52 套官方拓展包水印，羊皮纸正片叠底 / 武器亮化）
    4) 水印标准 / 迷你系列切换

【三、样式（Style）面板选项】
点击顶部“样式设置”标签页（快捷键 Alt+2，勾选“本张卡牌使用特殊设置”可单卡独立调整）：
- 背景图片　　：默认“单张”（1:√2 比例 540×764），支持“无”及 A2x1~A5x2 等 50 张全景拼图背景
- X偏移 / Y偏移：自由微调卡牌在背景画布中的相对像素位置（正数向右/向下，负数向左/向上）
- 规则文字粗体：
    · 自动（默认）：自动为炉石关键词与冒号加粗
    · 手动　　　　：手动使用 Ctrl+B（粗体）或 Ctrl+I（斜体）精细控制

【四、导出图片】
- 菜单“文件 -> 导出 -> 卡牌图像”导出单张，或“全部卡牌图像”批量导出 PNG。
- 默认画布尺寸 540×764（严格 1:√2 比例），卡牌本体严格保持 540×670 客户端精度。

【五、致谢与协议】
- 引擎：Magic Set Editor 2.6.4（GPLv2+）及客户端精确排版补丁
- 卡牌图层素材：CardmonyOS（MIT License）
"""


def find_required_dlls(exe_dir, exe_name="magicseteditor.exe"):
    """Compute exact transitive closure of local DLLs required by exe_name."""
    visited = set()
    needed = []
    queue = [exe_name]
    while queue:
        cur = queue.pop(0)
        cl = cur.lower()
        if cl in visited:
            continue
        visited.add(cl)
        full = os.path.join(exe_dir, cur)
        if not os.path.exists(full):
            continue
        if cur.lower() != exe_name.lower():
            needed.append(cur)
        out = subprocess.check_output([OBJDUMP, "-p", full], text=True, errors="replace")
        for dll in re.findall(r"DLL Name:\s+(\S+)", out):
            if dll.lower() not in visited and os.path.exists(os.path.join(exe_dir, dll)):
                queue.append(dll)
    return sorted(needed)


def zip_directory(src_dir, dst_zip):
    with zipfile.ZipFile(dst_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, _, files in os.walk(src_dir):
            for fn in sorted(files):
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, src_dir)
                zf.write(full, rel)


def verify_standalone(stage_dir, sample_set):
    """Run magicseteditor.exe --render with clean Windows-only PATH (no MSYS2)."""
    out_dir = os.path.join(tempfile.gettempdir(), "mse_release_verify")
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir, exist_ok=True)

    clean_env = dict(os.environ)
    clean_env["PATH"] = r"C:\Windows\System32;C:\Windows;C:\Windows\System32\Wbem"

    exe = os.path.join(stage_dir, "magicseteditor.exe")
    p = subprocess.run(
        [exe, "--render", sample_set, out_dir],
        cwd=stage_dir,
        env=clean_env,
        capture_output=True,
        text=True,
    )
    rendered = sorted(f for f in os.listdir(out_dir) if f.lower().endswith(".png"))
    if p.returncode != 0 or "WARNING" in p.stdout or "ERROR" in p.stdout or len(rendered) != 10:
        raise RuntimeError(
            f"Standalone release check FAILED: rc={p.returncode}, rendered={len(rendered)}\n"
            f"STDOUT:\n{p.stdout}\nSTDERR:\n{p.stderr}"
        )
    print(f"Standalone clean-PATH verification PASS: {len(rendered)} cards rendered, 0 warnings, 0 errors!")
    shutil.rmtree(out_dir, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="v2.0")
    args = ap.parse_args()

    rel_root = os.path.join(ROOT, "release")
    pkg_name = f"MSE-HearthstoneV2-{args.version}"
    stage_dir = os.path.join(rel_root, pkg_name)
    zip_path = os.path.join(rel_root, f"{pkg_name}-win64.zip")

    if os.path.isdir(stage_dir):
        shutil.rmtree(stage_dir)
    os.makedirs(stage_dir, exist_ok=True)

    # 1. Main executable + exact transitive DLL closure
    shutil.copy2(os.path.join(BUILD_DIR, "magicseteditor.exe"), os.path.join(stage_dir, "magicseteditor.exe"))
    dlls = find_required_dlls(BUILD_DIR)
    for dll in dlls:
        shutil.copy2(os.path.join(BUILD_DIR, dll), os.path.join(stage_dir, dll))

    # 2. Bundled client fonts
    shutil.copytree(os.path.join(BUILD_DIR, "fonts"), os.path.join(stage_dir, "fonts"))

    # 3. MSE UI resources (excluding build-only win32_res.rc)
    shutil.copytree(
        os.path.join(BUILD_DIR, "resource"),
        os.path.join(stage_dir, "resource"),
        ignore=shutil.ignore_patterns("win32_res.rc"),
    )

    # 4. Data packages (ONLY HearthstoneV2 + chs/en locales)
    dst_data = os.path.join(stage_dir, "data")
    os.makedirs(dst_data, exist_ok=True)
    for pkg in KEEP_DATA_PACKAGES:
        src_p = os.path.join(BUILD_DIR, "data", pkg)
        if not os.path.isdir(src_p):
            raise FileNotFoundError(f"Required package missing: {src_p}")
        shutil.copytree(src_p, os.path.join(dst_data, pkg))

    # 5. Zipped showcase .mse-set (so group members can open it directly)
    sample_set = os.path.join(stage_dir, "示例套牌_全卡型展示.mse-set")
    zip_directory(SHOWCASE_SRC, sample_set)

    # 6. Chinese usage README
    with open(os.path.join(stage_dir, "使用说明.txt"), "w", encoding="utf-8-sig") as f:
        f.write(README_TXT.lstrip())

    # 7. Verify standalone execution under stripped clean PATH (no MSYS2)
    verify_standalone(stage_dir, sample_set)

    # 8. Create distributable ZIP with top-level folder inside
    if os.path.exists(zip_path):
        os.remove(zip_path)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, _, files in os.walk(stage_dir):
            for fn in sorted(files):
                full = os.path.join(root, fn)
                arc = os.path.relpath(full, rel_root)
                zf.write(full, arc)

    stage_mb = sum(
        os.path.getsize(os.path.join(r, f))
        for r, _, fs in os.walk(stage_dir)
        for f in fs
    ) / (1024 * 1024)
    zip_mb = os.path.getsize(zip_path) / (1024 * 1024)
    print(f"\nRelease ready:")
    print(f"  Folder: {stage_dir} ({stage_mb:.2f} MB, {len(dlls)} DLLs)")
    print(f"  ZIP:    {zip_path} ({zip_mb:.2f} MB)")


if __name__ == "__main__":
    main()
