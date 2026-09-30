# -*- coding: utf-8 -*-
"""回归测试：测试上下文下 paths 必须把数据区指到临时目录。

锁定不变量：本文件以测试上下文加载时，数据目录绝不解析到真实（ProgramData）数据区。
若 `_ensure_test_isolation` 被移除，这里会解析到真实数据区并断言失败。
"""
import os
import sys
import unittest

# 本文件自身即满足测试上下文（顶部 import unittest + sys.argv 含 tests/），
# 确保 paths 模块在导入时已经触发隔离。若隔离被移除，这里会解析到真实数据区。
SRC_WEB = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src', 'web'))
if SRC_WEB not in sys.path:
    sys.path.insert(0, SRC_WEB)

import backend.paths as paths  # noqa: E402


class TestPathIsolation(unittest.TestCase):
    def test_test_context_uses_temp_data_dir(self):
        d = paths.get_user_data_dir()
        self.assertNotIn('ProgramData', d, '测试上下文下仍指向生产数据区，隔离失效')
        self.assertIn('dbox_tests_', d, '未落到测试临时目录')
        cfg = paths.get_user_config_dir()
        self.assertNotIn('ProgramData', cfg, '配置目录也应在临时区')
        self.assertIn('dbox_tests_', cfg)

    def test_normal_context_uses_real_dir(self):
        # 单独子进程模拟「正常启动」（无测试信号），必须解析到 ProgramData。
        import subprocess
        src_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src'))
        # backend 在 src/web 下，shared 在 src 下，两者都要在 sys.path 里
        code = (
            'import sys; sys.path[:0]=[%r,%r]; sys.argv=["x","main.py"];'
            'import backend.paths as p; print(p.get_user_data_dir())'
        ) % (SRC_WEB, src_root)
        # 必须给子进程干净环境：套件模式（-m unittest）下本进程带着 tests/__init__.py 设的
        # 隔离变量，子进程继承后就不再是「正常上下文」，这条测试也就失去意义。
        clean_env = {k: v for k, v in os.environ.items()
                     if k not in ('DBOX_TEST_MODE', 'DBOX_DATA_DIR',
                                  'DBOX_DATA_ROOT', 'DBOX_USER_CONFIG_DIR', 'DBOX_LOG_DIR')}
        out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                             timeout=30, env=clean_env).stdout.strip()
        self.assertTrue(out, '正常上下文解析失败：空输出')
        self.assertNotIn('dbox_tests_', out, '正常上下文不应落到测试临时目录')
        expected = 'ProgramData' if sys.platform.startswith('win') else '/var/lib/Dbox'
        self.assertIn(expected, out, '正常上下文未指向平台数据区')
