"""Verify an extracted MCT431 export. Read-only; no hardware or network access."""
from pathlib import Path
import argparse,hashlib,sys

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package',type=Path)
    root=parser.parse_args().package.resolve();failures=[];count=0
    for line in (root/'CHECKSUMS_SHA256.txt').read_text(encoding='utf-8').splitlines():
        expected,name=line.split('  ',1);p=(root/name).resolve()
        if not p.is_relative_to(root) or not p.is_file():failures.append(name);continue
        h=hashlib.sha256()
        with p.open('rb') as f:
            for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
        if h.hexdigest()!=expected:failures.append(name)
        count+=1
    print(f'Checked {count} files; failures: {len(failures)}')
    for name in failures:print(name)
    return bool(failures)

if __name__=='__main__':sys.exit(main())
