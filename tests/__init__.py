# -*- coding: utf-8 -*-
"""测试包：把数据目录强制隔离到临时目录。

隔离必须发生在任何 src 模块被导入之前：`backend.paths` 在导入时就把数据目录定下来，
一旦先绑到真实运行库，之后再改环境变量已无效，`db.drop_all()` 会删掉真实数据。
包级 __init__.py 正是这个时机——`python -m unittest tests.xxx` 会先导入本包。
直接以脚本运行（python tests/xxx.py）不导入本包，那种跑法由
`backend/paths._ensure_test_isolation` 兜住。
"""
import os
import tempfile as _tempfile

if not os.environ.get('DBOX_DATA_DIR'):
    _TMP = _tempfile.mkdtemp(prefix='dbox_tests_')
    os.environ['DBOX_DATA_DIR'] = os.path.join(_TMP, 'data')
    os.environ.setdefault('DBOX_USER_CONFIG_DIR', os.path.join(_TMP, 'config'))
