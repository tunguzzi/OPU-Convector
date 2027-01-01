"""Opt-in 3-GiB CMYK import + lossless round trip. Run from the repository root.
Create a sparse fixture on a supporting filesystem with --create FILE. Use the
Windows worker Python with --verify FILE. Never use an existing source as FILE.
"""
import argparse
from pathlib import Path
import struct
import sys
import tempfile
import time
import zlib

W, H, ROWS, OFFSET = 32768, 24576, 16, 16384
BLOCK = W * ROWS * 4
COUNT = H // ROWS
assert W*H*4 == 3*1024**3

def create(path):
    # Classic TIFF, using unsigned offsets beyond 2 GiB and unequal DPI.
    rows = [(256,4,1,W), (257,4,1,H), (258,3,4,256), (259,3,1,1),
            (262,3,1,5), (273,4,COUNT,512), (274,3,1,1), (277,3,1,4),
            (278,4,1,ROWS), (279,4,COUNT,512+4*COUNT), (282,5,1,264),
            (283,5,1,272), (284,3,1,1), (296,3,1,2), (332,3,1,1)]
    with path.open('xb') as f:
        f.write(struct.pack('<2sHIH', b'II', 42, 8, len(rows)))
        for row in rows:
            f.write(struct.pack('<HHII', *row))
        f.write(bytes(4))
        f.seek(256)
        f.write(struct.pack('<4H4I', 8,8,8,8,150,1,180,1))
        f.seek(512)
        for k in range(COUNT):
            f.write(struct.pack('<I', OFFSET+BLOCK*k))
        f.write(struct.pack('<I',BLOCK)*COUNT)
        for k in range(COUNT):
            f.seek(OFFSET+BLOCK*k)
            f.write(struct.pack('<I',k+1)*128)
            f.seek(OFFSET+BLOCK*(k+1)-4)
            f.write(struct.pack('>I',k+1))
    print(path, path.stat().st_size)

def verify(path):
    sys.path.insert(0,'runtime')
    import engine as e
    from pypdf import PdfReader
    start=time.monotonic()
    stamp=path.stat().st_mtime_ns
    inf=e.import_one(path,False)
    assert inf[1:]==['TIFF', OFFSET+BLOCK*COUNT, 1, '32768 × 24576 px', 'CMYK'],inf
    src=e.Source(path,[0],False,'1')
    opt=e.Options.parse('PDF,auto,0,0,fit,0;mode=wide;threshold=100')
    preview=e.production.report('preview',[src],opt)
    expected=(W*25.4/150,H*25.4/180)
    assert preview[0] and all(abs(float(x)-y)<.01 for x,y in zip(preview[1:3],expected))
    print('3 GiB preview in %.2fs' % (time.monotonic()-start), preview[1:4], flush=True)
    with tempfile.TemporaryDirectory() as work:
        result=Path(work)/'large.pdf'
        e.export([src],opt,'batch',result,False)
        print('PDF written after %.2fs' % (time.monotonic()-start), result.stat().st_size, flush=True)
        page=PdfReader(result).pages[0]
        dims=[float(v)*page.user_unit/e.POINTS for v in (page.mediabox.width,page.mediabox.height)]
        assert all(abs(x-y)<.001 for x,y in zip(dims,expected)),dims
        objects=page['/Resources']['/XObject']
        total=0
        with path.open('rb') as original:
            original.seek(OFFSET)
            for i in range(len(objects)):
                obj=objects['/Image%d'%(i+1)]
                assert obj['/Width']==W and obj['/BitsPerComponent']==8
                assert obj['/Filter']=='/FlateDecode'
                assert obj['/ColorSpace'][1].get_object()['/N']==4
                decoder=zlib.decompressobj()
                data=obj._data
                count=0
                while data:
                    chunk=decoder.decompress(data,BLOCK)
                    assert chunk==original.read(len(chunk)),(i,total)
                    data=decoder.unconsumed_tail
                    count+=len(chunk)
                assert decoder.eof and count==W*obj['/Height']*4
                total+=count
        assert total==W*H*4 and path.stat().st_mtime_ns==stamp
        print('PASS: all',total,'CMYK bytes,',len(objects),'lossless strips, mm',dims)

if __name__=='__main__':
    args=argparse.ArgumentParser()
    mode=args.add_mutually_exclusive_group(required=True)
    mode.add_argument('--create',type=Path)
    mode.add_argument('--verify',type=Path)
    flags=args.parse_args()
    if flags.create: create(flags.create)
    else: verify(flags.verify)
