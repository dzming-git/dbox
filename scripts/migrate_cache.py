#!/usr/bin/env python3
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
from shared.cache_store import migrate_legacy_cache, CachePartition
from shared.data_paths import data_root

# 数据区走 shared.data_paths（DBOX_DATA_DIR 可覆盖）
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
