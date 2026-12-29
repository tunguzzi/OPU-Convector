from pathlib import Path
import os
from PIL import Image,ImageDraw
from docx import Document
from docx.shared import Pt,Mm,RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.section import WD_SECTION_START,WD_ORIENT
from pptx import Presentation
from pptx.util import Inches,Pt as PPt
from pptx.dml.color import RGBColor as PColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
root=Path(__file__).parent
os.chdir(root)
im=Image.new('RGBA',(900,320),(100,70,200,0))
d=ImageDraw.Draw(im)
d.rounded_rectangle((1,1,899,319),25,fill=(48,39,88))
d.polygon([(0,319),(170,133),(245,227),(471,73),(719,319)],fill=(255,118,92))
d.ellipse((668,32,858,222),fill=(255,206,130))
im.save('sample.png')
doc=Document()
s=doc.sections[0]
s.page_width=Mm(210);s.page_height=Mm(297)
s.left_margin=s.right_margin=Mm(18)
s.top_margin=s.bottom_margin=Mm(20)
s.header.paragraphs[0].text='ОПУ  /  Тест импорта'
s.footer.paragraphs[0].text='Тест локального импорта  •  Документ 01'
doc.add_heading('Подготовка макетов',0)
par=doc.add_paragraph()
par.add_run('Формат печати. ').bold=True
par.add_run('Красный текст на русском! ').font.color.rgb=RGBColor.from_string('EC4730')
par.add_run('Перед печатью проверьте ширину рулона и координаты объектов. ' * 3)
doc.add_paragraph('Выберите профиль и количество.',style='List Number')
doc.add_paragraph('Сохраните готовый файл.',style='List Number')
par=doc.add_paragraph()
par.alignment=WD_ALIGN_PARAGRAPH.CENTER
par.add_run().add_picture('sample.png',width=Mm(154))
doc.add_heading('Перечень материалов',level=2)
tab=doc.add_table(rows=4,cols=3,style='Table Grid')
for i,row in enumerate([['Название','Размер, мм','Кол-во'],['Плакат «Лето»','210 × 297','150'],['Баннер «Москва»','3000 × 2000','3'],['Листовка','105 × 148','20']]):
    for j,value in enumerate(row):
        t=tab.cell(i,j).paragraphs[0].add_run(value)
        t.bold=i==0
doc.add_page_break()
doc.add_heading('Страница 2',1)
p=doc.add_paragraph('Текст второго листа. ' * 30);p.paragraph_format.first_line_indent=Mm(12);p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
sec=doc.add_section(WD_SECTION_START.NEW_PAGE)
sec.orientation=WD_ORIENT.LANDSCAPE
sec.page_width=Mm(297);sec.page_height=Mm(210)
doc.add_heading('Альбомная страница 3',1)
doc.add_paragraph('Последний абзац с переносом\nи подчёркнутым текстом.').runs[0].underline=True
doc.save('demo.docx')
prs=Presentation()
prs.slide_width=Inches(13+1/3)
prs.slide_height=Inches(7.5)
s=prs.slides.add_slide(prs.slide_layouts[0])
s.shapes.title.text="Обложка презентации"
s.placeholders[1].text="ОПУ Конвектор  •  Кириллица"
s=prs.slides.add_slide(prs.slide_layouts[1])
s.shapes.title.text="Оборудование и материалы"
s.placeholders[1].text="Индивидуальный расчёт количества\nПечать на рулоне шириной 1600 мм\nПроверка ПДФ"
s.placeholders[1].text_frame.paragraphs[1].level=1
s.shapes.add_picture('sample.png',Inches(7.3),Inches(3.1),Inches(5.5))
s=prs.slides.add_slide(prs.slide_layouts[6])
bg=s.background.fill;bg.solid();bg.fore_color.rgb=PColor(35,29,60)
square=s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,Inches(.45),Inches(.42),Inches(8.7),Inches(1.3))
square.fill.solid();square.fill.fore_color.rgb=PColor(108,69,199)
square.line.fill.background()
square.text='План выпуска'
square.text_frame.paragraphs[0].font.size=PPt(34)
square.text_frame.paragraphs[0].font.bold=True
square.text_frame.paragraphs[0].font.color.rgb=PColor(255,255,255)
table=s.shapes.add_table(4,3,Inches(.45),Inches(2),Inches(8.7),Inches(3.3)).table
for i,row in enumerate([['Файл','Размер','Тираж'],['Афиша','A3','2'],['Визитки','90 × 50','50'],['Брошюра','A5','100']]):
    for j,value in enumerate(row):table.cell(i,j).text=value
s.shapes.add_picture('sample.png',Inches(9.55),Inches(2.6),Inches(3.4)).rotation=12
c=s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(10.3), Inches(.42), Inches(1.4), Inches(1.4))
c.fill.solid();c.fill.fore_color.rgb=PColor(238,85,40);c.line.fill.background()
c.text='03'
prs.save('demo.pptx')

