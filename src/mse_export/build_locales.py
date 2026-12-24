"""Build complete, zero-warning MSE 2.6.4 `en.mse-locale` and `chs.mse-locale` packages.

Replaces the legacy 2013 MSE 2.0.0 locales in `build_mse_static/data/` (which lacked 354+
MSE 2.6.4 keys) with the official MSE 2.6.4 `en.mse-locale` and a 100%-translated
Simplified Chinese `chs.mse-locale` based on `mse-source/data/ch-s.mse-locale`.

Usage:
    python src/mse_export/build_locales.py
"""
import argparse
import os
import re
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC_EN = os.path.join(ROOT, "mse-source", "data", "en.mse-locale")
SRC_CHS = os.path.join(ROOT, "mse-source", "data", "ch-s.mse-locale")

# Complete Simplified Chinese translations for all 252 untranslated MSE 2.6.4 keys
# plus fixes for minor upstream typos in ch-s.mse-locale.
# Format: (section, key) -> translated value (multiline strings use '\n' -> indented with '\t\t')
TRANSLATIONS = {
    # ---- menu ----
    ("menu", "save set as"): "套牌另存为...\tF12",
    ("menu", "save set as directory"): "将套牌另存为目录...",
    ("menu", "default reset"): "恢复默认值",
    ("menu", "search cards"): "搜索卡牌\tCtrl+K",
    ("menu", "rotate 0"): "正常",
    ("menu", "rotate 270"): "顺时针旋转 90°",
    ("menu", "rotate 90"): "逆时针旋转 90°",
    ("menu", "rotate 180"): "上下翻转 180°",
    ("menu", "add card double"): "添加双面卡牌(&A)\tCtrl+Shift+Enter",
    ("menu", "add card csv"): "从 CSV 或 TSV 导入卡牌...",
    ("menu", "add card json"): "从 JSON 导入卡牌...",
    ("menu", "link card"): "将卡牌关联到所选卡牌(&L)...",
    ("menu", "copy card and links"): "复制所选卡牌及其关联卡牌\tCtrl+Shift+C",
    ("menu", "bulk modify"): "批量修改多张卡牌(&M)...",
    ("menu", "font"): "字体选择器...",
    ("menu", "underline"): "下划线\tCtrl+U",
    ("menu", "strikethrough"): "删除线",
    ("menu", "color text"): "颜色选择器...",
    ("menu", "bullet point"): "项目符号",
    ("menu", "no spelling suggestions"): "（无拼写建议）",
    ("menu", "graph"): "图表",
    ("menu", "console"): "控制台",
    ("menu", "clear console"): "清空控制台\tCtrl+L",
    ("menu", "cards tab"): "卡牌编辑\tAlt+1",
    ("menu", "style tab"): "样式设置\tAlt+2",
    ("menu", "set info tab"): "套牌信息\tAlt+3",
    ("menu", "keywords tab"): "关键词\tAlt+4",
    ("menu", "stats tab"): "统计图表\tAlt+5",
    ("menu", "random pack tab"): "随机补充包\tAlt+6",
    ("menu", "console tab"): "控制台\tAlt+7",
    ("menu", "documentation"): "文档(&D)...",

    # ---- help ----
    ("help", "save set as directory"): "将套牌保存为目录，每张卡牌单独保存为文件",
    ("help", "exit"): "退出 Magic Set Editor（如有未保存更改将提示保存）",
    ("help", "add card csv"): "从逗号分隔值（CSV）或制表符分隔值（TSV）文件添加卡牌",
    ("help", "add card json"): "从 JSON 文件添加卡牌",
    ("help", "default reset"): "将所选字段恢复为默认值",
    ("help", "add card double"): "向当前套牌添加一张带有背面的新空白双面卡牌",
    ("help", "link card"): "将一张或多张卡牌关联到当前所选卡牌",
    ("help", "copy card and links"): "复制当前所选卡牌以及与其关联的所有卡牌",
    ("help", "bulk modify"): "一次性批量修改多张卡牌",
    ("help", "strikethrough"): "为所选文字添加删除线",
    ("help", "color text"): "更改所选文字的颜色",
    ("help", "bullet point"): "在所选文字开头添加项目符号",
    ("help", "font"): "打开字体选择对话框以修改所选文字",
    ("help", "pie"): "饼形图，每一份的大小取决于卡牌数量",
    ("help", "scatter"): "散点图，每个散点的大小取决于卡牌数量",
    ("help", "scatter pie"): "散饼图，每个散点都是一个小型饼形图",
    ("help", "clear console"): "清空控制台输出",
    ("help", "index"): "打开帮助目录",
    ("help", "website"): "打开 MSE 官方网站",
    ("help", "about"): "显示程序版本与关于信息",
    ("help", "documentation"): "打开 MSE 官方文档网站",
    ("help", "rotate"): "旋转与斜切形状",
    ("help", "drag to shear"): "拖拽以斜切所选 %s",
    ("help", "fill"): "使用填充颜色渐变绘制此形状",
    ("help", "accent"): "使用强调色绘制此形状",

    # ---- tool ----
    ("tool", "style tab"): "样式设置",
    ("tool", "stats tab"): "统计图表",
    ("tool", "console tab"): "控制台",
    ("tool", "clear console"): "清空控制台",
    ("tool", "search cards"): "搜索卡牌 (Ctrl+K)",
    ("tool", "card counts selected"): "已选 1 张",
    ("tool", "card counts selecteds"): "已选 %s 张",
    ("tool", "card counts hidden"): "已隐藏 1 张",
    ("tool", "card counts hiddens"): "已隐藏 %s 张",
    ("tool", "card counts back"): "（其中 1 张为背面）",
    ("tool", "card counts backs"): "（其中 %s 张为背面）",
    ("tool", "card counts total"): "共 %s 张",
    ("tool", "fill"): "填充",
    ("tool", "accent"): "强调色",

    # ---- tooltip ----
    ("tooltip", "underline"): "下划线",
    ("tooltip", "clear console"): "清空控制台",
    ("tooltip", "add card double"): "添加双面卡牌",
    ("tooltip", "link card"): "将卡牌关联到所选卡牌",
    ("tooltip", "copy card and links"): "复制所选卡牌及其关联卡牌",
    ("tooltip", "strikethrough"): "删除线",
    ("tooltip", "color text"): "颜色",
    ("tooltip", "bullet point"): "项目符号",
    ("tooltip", "font"): "字体",
    ("tooltip", "fill"): "以填充颜色渐变绘制",
    ("tooltip", "accent"): "以强调色绘制",

    # ---- label ----
    ("label", "card notes"): "卡牌备注：",
    ("label", "pack selection"): "选择补充包类型",
    ("label", "pack totals"): "总计",
    ("label", "pack name"): "补充包名称",
    ("label", "total cards"): "总计",
    ("label", "search game list"): "筛选游戏",
    ("label", "search stylesheet list"): "筛选样式模板",
    ("label", "windows"): "打开套牌",
    ("label", "scale"): "使用以下缩放比例：",
    ("label", "original with dimensions"): "原始图像（%s × %s）：",
    ("label", "result with dimensions"): "裁切结果（%s × %s）：",
    ("label", "size to fit"): "按比例适应(&F)",
    ("label", "force to fit"): "拉伸填满(&O)",
    ("label", "selection left"): "左边距(&L)",
    ("label", "selection top"): "顶边距(&T)",
    ("label", "selection width"): "宽度(&W)",
    ("label", "selection height"): "高度(&H)",
    ("label", "selection center both"): "水平并垂直居中",
    ("label", "fix aspect ratio"): "锁定宽高比（宽/高）",
    ("label", "zoom amount"): "缩放比例",
    ("label", "zoom amount x"): "X 轴缩放(&X)",
    ("label", "zoom amount y"): "Y 轴缩放(&Y)",
    ("label", "installer size"): "大小：",
    ("label", "installer status"): "状态：",
    ("label", "sides"): "边数",
    ("label", "custom link"): "自定义...",
    ("label", "custom link selected"): "生成源、正面、融合组件等...",
    ("label", "custom link linked"): "衍生物、背面、融合结果等...",
    ("label", "custom link undefined"): "未定义",
    ("label", "linked cards relation"): "请选择所选卡牌（“%s”）与关联卡牌之间的关系类型：",
    ("label", "selected card"): "所选卡牌：",
    ("label", "linked cards"): "关联卡牌：",
    ("label", "select linked cards"): "选择最多 32 张要关联的卡牌：",
    ("label", "bulk modify selection"): "需要修改哪些卡牌：",
    ("label", "bulk modify all"): "全部卡牌",
    ("label", "bulk modify filtered"): "当前筛选的卡牌",
    ("label", "bulk modify selected"): "当前选中的卡牌",
    ("label", "bulk modify predicate"): "满足特定条件的卡牌",
    ("label", "bulk modify predicate description"): "卡牌必须满足什么条件才会被修改：",
    ("label", "bulk modify predicate example"): "示例（小型万智牌生物）：",
    ("label", "bulk modify field"): "需要修改哪个字段：",
    ("label", "bulk modify mod description"): "新值应为：",
    ("label", "web request address"): "正在从以下网址获取数据：",
    ("label", "stylesheet dep not found"): (
        "你尝试打开的套牌使用了样式表“%s”。\n"
        "已找到该样式表，但缺少其依赖项“%s”。\n"
        "请选择其他样式表，或尝试在线查找。"
    ),
    ("label", "searching online"): "正在在线搜索...",
    ("label", "searching online fail"): "未在线找到",
    ("label", "found online downloading"): "已在线找到！正在下载...",
    ("label", "found online installing"): "已在线找到！正在安装...",
    ("label", "found online fail"): "安装失败",
    ("label", "dark mode"): "深色模式",
    ("label", "dark mode system"): "跟随系统设置",
    ("label", "dark mode no"): "浅色模式",
    ("label", "dark mode yes"): "深色模式",
    ("label", "card list display"): "卡牌列表显示",
    ("label", "import"): "导入",
    ("label", "clipboard"): "剪贴板",
    ("label", "use export scale"): "使用导出缩放比例",
    ("label", "export around 300"): "约 300 DPI",
    ("label", "export force 300"): "强制 300 DPI",
    ("label", "export force 150"): "强制 150 DPI",
    ("label", "export desc"): "导出卡牌为图像时：",
    ("label", "import desc"): "导入卡牌插画图像时：",
    ("label", "clipboard desc"): "复制卡牌图像到剪贴板时：",
    ("label", "check what targets"): "检查以下内容的新版本",
    ("label", "add card csv sep"): "分隔符：",
    ("label", "add card csv tab"): "制表符 (Tab)",
    ("label", "add card csv comma"): "逗号 (,)",
    ("label", "add card csv semicolon"): "分号 (;)",
    ("label", "add card csv file"): "CSV 或 TSV 文件路径：",
    ("label", "importing cards"): "正在导入卡牌 %s / %s",
    ("label", "add card json type"): "JSON 文件类型：",
    ("label", "add card json custom"): "自定义 JSON 文件",
    ("label", "add card json path"): "文件中卡牌数组的路径：",
    ("label", "add card json file"): "文件路径：",
    ("label", "grid"): "辅助网格",
    ("label", "grid halves"): "二分网格",
    ("label", "grid thirds"): "三分网格",
    ("label", "grid fourths"): "四分网格",
    ("label", "grid fifths"): "五分网格",
    ("label", "none"): "无",
    ("label", "awaiting package list"): "（正在等待联网获取扩展包列表）",
    ("label", "updates found"): "检测到可用更新。\n是否打开扩展包管理器？",
    ("label", "downloading updates"): "正在下载扩展包（%s / %s）",
    ("label", "downloaded updates"): "已下载 %s / %s（%s%%）",
    ("label", "downloaded updates unknown"): "已下载 %s（总大小未知）",
    ("label", "installing updates"): "正在更新扩展包（%s / %s）",
    ("label", "installed updates"): "正在写入文件 %s / %s（%s%%）",
    ("label", "connecting updates"): "正在连接...",
    ("label", "removing updates"): "正在移除文件...",
    ("label", "updating cards"): "正在更新卡牌...",
    ("label", "current package"): "当前扩展包：%s",
    ("label", "folder name"): "文件夹名称：",
    ("label", "load image"): "双击加载图像",
    ("label", "edit symbol"): "双击编辑符号",
    ("label", "put space between cards"): "是否在卡牌之间留出间距？",
    ("label", "spacing print"): "卡牌之间的间距（毫米）",
    ("label", "bleed print"): "打印出血边距（毫米）",
    ("label", "cutter lines print"): "是否添加裁切辅助线？",
    ("label", "cutter lines all"): "全部显示",
    ("label", "cutter lines no intersect"): "仅在不穿过卡牌时显示",
    ("label", "cutter lines none"): "无",

    # ---- button ----
    ("button", "add custom pack"): "添加自定义补充包(&C)...",
    ("button", "evaluate"): "执行求值(&E)",
    ("button", "clear"): "清空(&C)",
    ("button", "open sets in new window"): "始终在新窗口中打开套牌(&W)",
    ("button", "rotation export"): "导出图像时保留\n预览旋转角度。",
    ("button", "bleed export"): "导出时添加基础\n打印出血边距。",
    ("button", "notes export"): "将卡牌备注写入\n图像元数据中。",
    ("button", "remove item"): "移除(&R)",
    ("button", "unlink"): "取消关联",
    ("button", "link select"): "选择",
    ("button", "metaimage export"): "允许在图像元数据中\n存储嵌入图像。",
    ("button", "dfc export"): "将正面和背面合并为\n单张图像导出。",
    ("button", "dfc copy"): "始终同时复制卡牌的\n正反两面。",
    ("button", "hide back faces"): "在卡牌列表中\n隐藏背面卡牌",
    ("button", "every 5 startups"): "每启动 5 次",
    ("button", "every 10 startups"): "每启动 10 次",
    ("button", "every 7 days"): "每 7 天",
    ("button", "every 30 days"): "每 30 天",
    ("button", "check app"): "仅检查主程序",
    ("button", "check games"): "主程序、游戏与样式模板",
    ("button", "check everything"): "全部内容",
    ("button", "allow image download"): (
        "允许自动下载网络图像。\n"
        "这可能会显著增加 JSON 和\n"
        "CSV 导入所需的时间。"
    ),
    ("button", "keep group"): "保持分组不变",
    ("button", "uninstall anyway"): "仍然卸载",
    ("button", "abort"): "中止",
    ("button", "find package online"): "在线搜索",

    # ---- title ----
    ("title", "about"): "关于 Magic Set Editor",
    ("title", "save set as directory"): "将套牌另存为目录",
    ("title", "slice image"): "裁切图片",
    ("title", "custom pack"): "自定义补充包类型",
    ("title", "magic set editor"): "Magic Set Editor",
    ("title", "magic set editor updater"): "更新程序",
    ("title", "%s - magic set editor"): "%s - Magic Set Editor",
    ("title", "link cards"): "将卡牌关联到所选卡牌",
    ("title", "bulk modify"): "批量修改卡牌",
    ("title", "web request"): "正在发送网络请求",
    ("title", "open image file"): "打开图像文件",
    ("title", "open symbol file"): "打开符号文件",
    ("title", "transfers"): "传输进度",
    ("title", "settings"): "设置",
    ("title", "add card csv"): "从 CSV 或 TSV 文件导入卡牌",
    ("title", "add card csv file"): "打开 CSV 或 TSV 文件",
    ("title", "add card json"): "从 JSON 文件导入卡牌",
    ("title", "add card json file"): "打开 JSON 文件",
    ("title", "importing cards"): "正在导入卡牌",
    ("title", "info"): "信息",
    ("title", "warning"): "警告",
    ("title", "error"): "错误",

    # ---- action ----
    ("action", "enter"): "换行",
    ("action", "soft line break"): "软换行",
    ("action", "shear"): "斜切 %s",
    ("action", "reorder parts"): "重新排序",
    ("action", "change symmetry copies"): "修改对称份数",
    ("action", "reorder cards"): "重排卡牌顺序",
    ("action", "update card"): "更新卡牌",
    ("action", "change link"): "更改卡牌关联",
    ("action", "change notes"): "修改备注",
    ("action", "change id"): "修改 ID",
    ("action", "change style"): "更改样式",
    ("action", "change all styles"): "更改样式（全部卡牌）",
    ("action", "use custom style"): "使用自定义样式",
    ("action", "show reminder text"): "显示提示文本",
    ("action", "hide reminder text"): "隐藏提示文本",
    ("action", "keyword mode"): "关键词模式",
    ("action", "bulk"): "批量%s",
    ("action", "reset"): "重置%s",
    ("action", "change region"): "更改区域类型",

    # ---- error ----
    ("error", "dependency not given"): (
        "扩展包“%s”使用了来自扩展包“%s”的文件，但未声明依赖关系。\n"
        "要解决此问题，请添加：\n"
        "depends on: %s %s"
    ),
    ("error", "no stylesheet specified for the set"): "未为套牌指定样式表",
    ("error", "unsupported field type"): "不支持的字段类型：“%s”",
    ("error", "unrecognized value"): "无法识别的值：“%s”，将默认使用 %s",
    ("error", "expected key"): "缺少预期键名：“%s”",
    ("error", "dimension not found"): "找不到统计维度“%s”",
    ("error", "remove packages modified"): (
        "即将移除 %s 个文件包，其中 %s 个在安装后被修改过。\n"
        "移除操作不可撤销。\n"
        "是否继续？"
    ),
    ("error", "file not found package like init"): (
        "找不到文件：“%s”（位于扩展包“%s”）\n"
        "如果此文件夹为空或不再使用，请将其删除。"
    ),
    ("error", "package name parse error"): "无法解析扩展包名称“%s”",
    ("error", "error loading set"): "加载套牌时出错：",
    ("error", "error updating card"): (
        "运行卡牌更新脚本时出错：\n"
        "样式表：%s\n"
        "更新前版本：%s\n"
        "卡牌：%s"
    ),
    ("error", "write to read only"): "试图写入已声明为只读的文件：“%s”",
    ("error", "uninstall read only"): (
        "扩展包“%s”包含以下只读文件：\n"
        "%s\n"
        "这些文件通常保存用户自定义的扩展内容。\n"
        "如果你修改过这些文件，建议在卸载此扩展包前先做好备份。"
    ),
    ("error", "nested folder"): (
        "文件夹“%s”中包含另一个同名文件夹。\n"
        "请将内层文件夹中的内容移动到外层文件夹中。"
    ),
    ("error", "icon too large"): "扩展包“%s”的图标文件过大，最大尺寸应为 105x105 像素。",
    ("error", "malformed soft line"): "发现格式异常的 <soft-line> 标签，已尝试自动修复。",
    ("error", "import not found"): "找不到文件：“%s”",
    ("error", "can't import image without set"): "导入文件“%s”前必须先保存或加载套牌文件",
    ("error", "can't download image without set"): "下载文件“%s”前必须先保存或加载套牌文件",
    ("error", "can't create file stream"): "无法创建文件流：“%s”",
    ("error", "can't write image to set"): "无法将图像写入套牌：“%s”",
    ("error", "can't import image"): "无法导入图像：“%s”",
    ("error", "can't download image"): "无法下载图像：“%s”",
    ("error", "import not image"): "文件路径未指向有效图像：“%s”",
    ("error", "download not image"): "网址未指向有效图像：“%s”",
    ("error", "no field with name"): "找不到 %s 字段：“%s”",
    ("error", "styling data not map"): "为“%s_data”提供的值不是映射（map）",
    ("error", "styling data without stylesheet"): "在设置样式表之前就为“%s_data”提供了值",
    ("error", "cant set value"): "无法设置 %s 的值“%s”，类型不匹配",
    ("error", "cant set image value"): "在字段“%s”中只能使用包内相对文件名，或通过 import_image/download_image 函数设置图像值",
    ("error", "cant set symbol value"): "在字段“%s”中只能使用包内相对文件名设置符号值",
    ("error", "add card csv file not found"): "无法找到或加载该 CSV 或 TSV 文件",
    ("error", "add card csv file malformed"): "CSV 或 TSV 文件格式错误，第“%s”行的列数与首行不一致",
    ("error", "add card json path not valid"): "JSON 文件中的路径无效",
    ("error", "add card json empty array"): "JSON 文件中的卡牌数组为空",
    ("error", "add card json file not found"): "无法找到或加载该 JSON 文件",
    ("error", "json set without game"): "缺少游戏定义，无法从 JSON 创建套牌",
    ("error", "json set without stylesheet"): "缺少样式表定义，无法从 JSON 创建套牌",
    ("error", "json unknown type"): "遇到未知类型的 JSON 值",
    ("error", "json unknown script type"): "无法将脚本值转换为 JSON",
    ("error", "json cant parse"): "解析 JSON 文件失败",
    ("error", "json cant convert"): "从 JSON 导入时输入必须为字符串",
    ("error", "json cant concat"): "无法将映射与数组合并",
    ("error", "mse map duplicate key"): "MSE 脚本映射包含重复键：“%s”。转换为 JSON 时将丢弃其中一个",
    ("error", "import empty file"): "%s 文件为空",
    ("error", "import missing fields"): (
        "%s 文件包含以下未能导入的条目，\n"
        "因为找不到对应的卡牌字段：%s"
    ),
    ("error", "more keys than values"): "函数 make_map 中给出的键多于值！（键：%s）",
    ("error", "more values than keys"): "函数 make_map 中给出的值多于键！（键：%s）",
    ("error", "blending different sizes"): "函数“%s”中用于混合的两张图像尺寸必须一致（一张为 %s，另一张为 %s）",
    ("error", "blending different mask"): "函数“%s”中用于混合的图像和遮罩尺寸必须一致（图像为 %s，遮罩为 %s）",
    ("error", "negative image width"): "函数“%s”创建了宽度为零或负数的图像",
    ("error", "negative image height"): "函数“%s”创建了高度为零或负数的图像",
    ("error", "can't load image"): "加载图像失败，请确保图像的实际格式与文件扩展名一致。",
    ("error", "can't save symbol"): "保存符号文件“%s”失败。",
    ("error", "can't write symbol"): "写入符号文件“%s”失败。",
    ("error", "symbol image has alpha"): "为获得最佳效果，图像应为不含透明通道的黑白图像。",
    ("error", "no card fields"): "游戏“%s”没有定义任何卡牌字段，请至少定义一个卡牌字段。",
    ("error", "reserved field name"): "“%s”是保留的卡牌字段名，请使用其他名称。",
    ("error", "duplicate field name"): "重复的备用卡牌字段名“%s”同时指向“%s”和“%s”。",
    ("error", "h margin too small for cutter"): "水平边距过小，无法添加裁切辅助线",
    ("error", "v margin too small for cutter"): "垂直边距过小，无法添加裁切辅助线",
    ("error", "not enough free links"): "卡牌“%s”的可用关联位不足，最多只能关联 32 张卡牌。",
    ("error", "not enough free links for copy"): "卡牌“%s”的可用关联位不足，无法完成复制。最多只能关联 32 张卡牌。",
    ("error", "could not link"): "以下卡牌已达到 32 个关联上限，无法继续关联：",
    ("error", "missing free links"): "该卡牌仅剩 %s 个可用关联位，请减少选择的卡牌数量。",
    ("error", "link duplicate"): "重复的本地化关联名称：“%s”同时映射到“%s”和“%s”。",
    ("error", "multiple front faces"): "卡牌“%s”关联了多张正面卡牌。",
    ("error", "multiple back faces"): "卡牌“%s”关联了多张背面卡牌。",
    ("error", "cant link to self"): "不能将卡牌关联到自身。（此操作已忽略。）",
    ("error", "no cards selected"): "未选择任何卡牌，请最多选择 32 张卡牌进行关联。",
    ("error", "could not find input"): "找不到输入卡牌。",
    ("error", "could not find linked"): "找不到关联卡牌。",
    ("error", "result not card or nil"): "%s 的返回值既不是卡牌也不是 nil。",
    ("error", "bulk modify value type unknown"): "不支持所选字段的类型（%s），请选择其他字段。",
    ("error", "bulk modify predicate is not bool"): "筛选条件必须求值为布尔值，但实际得到 %s。",
    ("error", "bulk modify mod is not string"): "修改表达式必须求值为字符串，但实际得到 %s。",
    ("error", "bulk modify mod is not color"): "修改表达式必须求值为颜色，但实际得到 %s。",
    ("error", "bulk modify mod is not image"): "修改表达式必须求值为图像，但实际得到 %s。请使用 import_image/download_image 函数设置图像字段。",
    ("error", "bulk modify mod is nil"): "卡牌“%s”的修改表达式求值为 nil，将不会应用修改。",
    ("error", "bulk modify no cards"): "没有可修改的卡牌。",
    ("error", "bulk modify no cards verify"): "没有卡牌满足筛选条件。",
    ("error", "bulk modify nothing"): "没有任何卡牌被修改。",
    ("error", "bulk modify success"): "成功修改的卡牌数量：%s。",
    ("error", "web request failed"): "网络请求失败。",
    ("error", "web request cant create"): "无法创建网络请求对象。",
    ("error", "web request corrupted"): "下载成功，但数据已损坏。",
    ("error", "web request unsupported format"): "下载成功，但数据格式不受支持。",
    ("error", "updating cards"): "正在更新卡牌。",

    # ---- type ----
    ("type", "collection"): "集合",
    ("type", "collection of"): "%s 集合",
    ("type", "object"): "对象",
    ("type", "boolean"): "布尔值",
    ("type", "nil"): "空值 (nil)",
    ("type", "export template"): "导出模板",
    ("type", "symbol"): "符号",
    ("type", "field"): "字段",
    ("type", "pack"): "补充包类型",
    ("type", "card region"): "卡牌区域",
    ("type", "card regions"): "卡牌区域",
    ("type", "extra card"): "额外卡牌",
    ("type", "styling"): "样式选项",
}

# Active C++ keys missing even from upstream MSE 2.6.4 en/ch-s locales
EXTRA_KEYS = {
    ("error", "cards bigger than page"): "卡牌尺寸大于纸张页面，无法完整打印。",
    ("error", "game import script not map"): "游戏导入脚本的返回值不是映射（map）。",
}

SECTIONS = ("menu", "help", "tool", "tooltip", "label", "button", "title", "type", "action", "error")


def parse_locale(path):
    secs = {}
    cur_sec = None
    cur_key = None
    for raw in open(path, encoding="utf-8-sig"):
        line = raw.rstrip("\r\n")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        ntabs = len(line) - len(line.lstrip("\t"))
        if ntabs == 0 and ":" in line:
            k, _ = line.split(":", 1)
            k = k.strip()
            if k in SECTIONS:
                cur_sec = k
                cur_key = None
                secs.setdefault(cur_sec, {})
            else:
                cur_sec = None
                cur_key = None
        elif ntabs == 1 and cur_sec and ":" in line:
            k, v = line.strip().split(":", 1)
            cur_key = k.strip()
            secs[cur_sec][cur_key] = v.strip()
        elif ntabs >= 2 and cur_sec and cur_key:
            secs[cur_sec][cur_key] += "\n" + line.strip()
    return secs


def patch_chs_locale_text(src_path):
    """Apply TRANSLATIONS onto mse-source/data/ch-s.mse-locale/locale preserving structure."""
    raw_lines = open(src_path, encoding="utf-8-sig").read().splitlines()
    out_lines = []
    cur_sec = None
    skip_continuations = False
    replaced = 0

    for line in raw_lines:
        stripped = line.strip()
        ntabs = len(line) - len(line.lstrip("\t"))

        if skip_continuations:
            if stripped and not stripped.startswith("#") and ntabs >= 2:
                continue
            skip_continuations = False

        if not stripped or stripped.startswith("#"):
            out_lines.append(line)
            continue

        if ntabs == 0 and ":" in line:
            k, _ = line.split(":", 1)
            ks = k.strip()
            cur_sec = ks if ks in SECTIONS else None
            out_lines.append(line)
            if cur_sec:
                for (esec, ekey), eval_s in EXTRA_KEYS.items():
                    if esec == cur_sec:
                        out_lines.append(f"\t{ekey}:\t{eval_s}")
                        replaced += 1
            continue

        if ntabs == 1 and cur_sec and ":" in line:
            k, _ = line.strip().split(":", 1)
            ks = k.strip()
            if (cur_sec, ks) in TRANSLATIONS:
                val = TRANSLATIONS[(cur_sec, ks)]
                replaced += 1
                skip_continuations = True
                if "\n" in val:
                    out_lines.append(f"\t{ks}:")
                    for sub in val.split("\n"):
                        out_lines.append(f"\t\t{sub}")
                else:
                    out_lines.append(f"\t{ks}:\t{val}")
                continue

        out_lines.append(line)

    return "\n".join(out_lines) + "\n", replaced


def verify_locale(en_path, chs_path):
    en = parse_locale(en_path)
    zh = parse_locale(chs_path)

    missing = [(s, k) for s in en for k in en[s] if k not in zh.get(s, {})]
    extra = [(s, k) for s in zh for k in zh[s] if k not in en.get(s, {}) and (s, k) not in EXTRA_KEYS]
    fmt_bad = []
    untrans = []
    for s in en:
        for k, ev in en[s].items():
            zv = zh[s][k]
            ec = len(re.findall(r"%[a-zA-Z0-9]", ev))
            zc = len(re.findall(r"%[a-zA-Z0-9]", zv))
            if ec != zc:
                fmt_bad.append((s, k, ec, zc))
            if not re.search(r"[\u4e00-\u9fff]", zv) and len(zv) > 1 and zv == ev:
                untrans.append((s, k, zv))

    print(f"Locale audit: missing={len(missing)}, extra={len(extra)}, fmt_mismatch={len(fmt_bad)}, remaining_en={len(untrans)}")
    if missing:
        raise RuntimeError(f"Missing keys: {missing[:10]}")
    if extra:
        raise RuntimeError(f"Extra keys: {extra[:10]}")
    if fmt_bad:
        raise RuntimeError(f"Format mismatches: {fmt_bad[:10]}")
    if untrans:
        print("  Remaining English (proper nouns):", untrans)


def deploy(out_dir):
    # 1. Sync MSE 2.6.4 official en.mse-locale
    dst_en = os.path.join(out_dir, "en.mse-locale")
    if os.path.isdir(dst_en):
        shutil.rmtree(dst_en)
    shutil.copytree(SRC_EN, dst_en)

    # 2. Build complete MSE 2.6.4 chs.mse-locale (replaces legacy 2013 chs.mse-locale)
    dst_chs = os.path.join(out_dir, "chs.mse-locale")
    if os.path.isdir(dst_chs):
        shutil.rmtree(dst_chs)
    shutil.copytree(SRC_CHS, dst_chs)
    chs_locale_path = os.path.join(dst_chs, "locale")
    text, n_rep = patch_chs_locale_text(chs_locale_path)
    with open(chs_locale_path, "w", encoding="utf-8-sig") as f:
        f.write(text)

    verify_locale(os.path.join(dst_en, "locale"), chs_locale_path)
    print(f"Deployed en.mse-locale + chs.mse-locale ({n_rep} entries translated) -> {out_dir}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "build_mse_static", "data"))
    args = ap.parse_args()
    deploy(args.out)


if __name__ == "__main__":
    main()
