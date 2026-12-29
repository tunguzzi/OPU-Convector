from pathlib import Path
import xlsxwriter
import openpyxl as xl
from openpyxl.drawing.image import Image
root=Path('qa_tables')
wb=xlsxwriter.Workbook(root/'Рисунок.xlsx')
sheet=wb.add_worksheet()
sheet.write('B3','Эмблема')
sheet.insert_image('B5','mark.png',{'x_scale':.36,'y_scale':.36})
sheet.write('B14','Поездка в Москву')
wb.close()
b=xl.Workbook()
s=b.active
s.add_image(Image('wide.png'),'A1')
b.save(root/'Эмблема.xlsx')

