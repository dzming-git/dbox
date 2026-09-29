#!/usr/bin/env python3
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
from shared.cache_store import migrate_legacy_cache, CachePartition
from shared.data_paths import data_root

# 数据区一律走 shared.data_paths（默认平台数据区，DBOX_DATA_DIR 可覆盖）。
# 原先写的是 os.environ.get('DBOX_DATA_DIR') or os.path.join(ROOT, 'data')：没设环境变量时
# 它会指向**源码树里的 data/**——这个错误假设被 .gitignore 的 `data/` 藏了很久（脚本看着能跑，
# 实际在往仓库里写）。
DATA = data_root()
MAP = [
    ('x', 'media', 'media_cache/lru', 'md5', 32, '', False),
    ('pixiv', 'img', 'img_cache', 'sha256', 32, '.bin', False),
    ('pixiv', 'ugoira', 'ugoira_cache', 'sha256', 32, '', True),
]

if __name__ == '__main__':
    print('start migrate, data=', DATA)
    for key, name, legacy_rel, kh, kl, ext, nested in MAP:
        legacy = os.path.join(DATA, 'plugins', key, legacy_rel)
        target = os.path.join(DATA, 'plugins', key, 'cache', name)
        part = CachePartition(target, key_hash=kh, key_len=kl, default_ext=ext, nested=nested)
        ok = migrate_legacy_cache(legacy, part, nested=nested)
        print('[migrate] %s/%s -> %s : done=%s' % (key, name, target, ok))
    print('migrate finished')
