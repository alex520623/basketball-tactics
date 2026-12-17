import sys, zipfile
from pathlib import Path
root=Path(sys.argv[1]).resolve()
dest=Path(sys.argv[2]).resolve()
paths=(root/'deployment/release-candidates.txt').read_text(encoding='utf-8-sig').splitlines()
files=[]
for rel in paths:
    p=root/rel
    if not rel or Path(rel).is_absolute() or '..' in Path(rel).parts or not p.resolve().is_relative_to(root) or p.is_symlink() or not p.is_file():
        raise ValueError(f'Invalid candidate: {rel}')
    files.append((p,rel))
with zipfile.ZipFile(dest,'x',compression=zipfile.ZIP_DEFLATED) as z:
    for p,rel in files: z.write(p,rel)
print('Candidate archive created; not authorization to distribute.')
