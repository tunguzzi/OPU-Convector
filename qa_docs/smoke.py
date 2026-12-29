from pathlib import Path
import sys
sys.path.append("runtime")
import officelayout as o
o.officefonts.register()
with o.ZipFile("qa_docs/demo.docx") as z:
    d=o.Package(z,"qa_docs/smoke.pdf",lambda:None)
    root=d.xml("word/document.xml")
    print(root.tag, list(d.rels("word/document.xml"))[:12],flush=True)
    f=o.Flow(d)
    f.section(o.Page())
    img=d.picture(d.linktype("word/document.xml","image"))
    f.lines(o.wrap([("Привет! Красивый номер 01\nМир",o.Font(size=26,bold=True,color=0x284899)),(img.sized(120,0),o.Font())],f.width))
    f.new()
    f.lines(o.wrap([("Широкоформатная печать\n Тест 123",o.Font(size=18,italic=True))],f.width))
    d.c.save()
