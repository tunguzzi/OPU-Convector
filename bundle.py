import gzip
from pathlib import Path
import struct
tmp=Path('runtime.gz.new')
with gzip.open(tmp,'wb',compresslevel=5) as stream:
    for source in sorted(Path('runtime').rglob('*')):
        if source.name=='cancel.job' or any(p.startswith('imports-') for p in source.parts) or not source.is_file() or '__pycache__' in source.parts:
            continue
        name=source.relative_to('runtime').as_posix().encode()
        stream.write(struct.pack('<i',len(name)))
        stream.write(name)
        stream.write(struct.pack('<i',source.stat().st_size))
        stream.write(source.read_bytes())
    stream.write(struct.pack('<i',0))

tmp.replace('runtime.gz')
