from pathlib import Path
import sys
sys.path.append("runtime")
import officelayout
for filename in sys.argv[1:]:
    path=Path('qa_docs',filename)
    out=path.with_name(path.name+".pdf")
    print(filename,officelayout.render(path,path.suffix,out,lambda:None),flush=True)
