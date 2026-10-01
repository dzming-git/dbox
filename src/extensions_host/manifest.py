"""脚本清单（manifest）加载：扫描 extensions/ 下所有脚本包。

目录约定（纯插件布局）：
    extensions/
        <plugin_a>/          # 每个子目录即一个自包含插件
            manifest.json
            backend/  ui/  workflows/  ...（插件私有，框架不关心内部结构）
        <plugin_b>/
        ...

框架只扫描 extensions/ 一级子目录，读取其 manifest.*；不关心插件内部实现，
也不在任何框架源码中硬编码插件 id——插件是否启用、如何挂载 UI、是否暴露独立
路由、是否轮询忙碌态，全部由 manifest 字段声明（详见 docs/development/plugin_architecture.md）。
"""
import os
import json

try:
    import yaml  # 可选依赖；未安装时仅支持 manifest.json
    _HAVE_YAML = True
except Exception:  # pragma: no cover
    _HAVE_YAML = False


def scripts_base_dir():
    """插件源码根目录，所有插件平铺于此（位置由 shared.data_paths 统一解析）。

    默认与源码仓库同级（``dbox-extensions/``）——插件各是独立 git 仓库，放仓库里只能靠
    .gitignore 藏起来，CI 也就看不到它们。可用环境变量 DBOX_EXTENSIONS_DIR 或配置区
    ``<config_root>/extensions.json`` 的 {"source_dir": ...} 覆盖。
    """
    from shared.data_paths import extensions_source_dir
    return extensions_source_dir()


def _load_one(ms_dir):
    candidates = ['manifest.json']
    if _HAVE_YAML:
        candidates += ['manifest.yaml', 'manifest.yml']
    for name in candidates:
        p = os.path.join(ms_dir, name)
        if not os.path.isfile(p):
            continue
        try:
            with open(p, 'r', encoding='utf-8') as f:
                data = json.load(f) if name.endswith('.json') else yaml.safe_load(f)
            if not isinstance(data, dict):
                return {'_dir': ms_dir, 'id': os.path.basename(ms_dir),
                        '_error': 'manifest 根节点必须是对象'}
            data['_dir'] = ms_dir
            # key 强制等于文件夹名（filesystem 唯一），作为数据库目录 / 缓存目录 /
            # URL 前缀的命名空间。manifest 里的 id 仅作显示名，不再用于路由或注册。
            folder = os.path.basename(ms_dir)
            data['_folder'] = folder
            data['id'] = folder
            data.setdefault('name', folder)
            data.setdefault('enabled', False)
            data.setdefault('interface', 1)
            data.setdefault('runtime', 'executable')
            data.setdefault('timeout', 0)
            # 透传 settings 段（插件独立设置页 schema）；框架按 schema 动态渲染表单。
            # 每项: {key, label, type, default, options?, required?, description?, group?}
            # type ∈ switch | text | number | radio | checkbox | select
            data.setdefault('settings', [])
            return data
        except Exception as e:
            return {'_dir': ms_dir, 'id': os.path.basename(ms_dir), '_error': str(e)}
    return None


def load_all(base=None):
    base = base or scripts_base_dir()
    scripts = {}
    if not os.path.isdir(base):
        return scripts
    for entry in sorted(os.listdir(base)):
        ms_dir = os.path.join(base, entry)
        if not os.path.isdir(ms_dir):
            continue
        m = _load_one(ms_dir)
        if m and 'id' in m:
            scripts[m['id']] = m
    return scripts
