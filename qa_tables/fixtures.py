from pathlib import Path
import sys
sys.path.insert(0,"qa_tables/libs")
import xlsxwriter, xlwt
from datetime import datetime
import openpyxl as xl
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.pagebreak import Break
from zipfile import ZipFile
from odf.opendocument import OpenDocumentSpreadsheet
from odf.style import Style,TableCellProperties,TextProperties,TableColumnProperties,PageLayout,PageLayoutProperties,MasterPage
from odf.table import Table, TableRow,TableColumn,TableCell,CoveredTableCell
from odf.text import P
root=Path('qa_tables')
wb=xlsxwriter.Workbook(root/'Заказы.xlsx')
ws=wb.add_worksheet('План продаж')
ws.set_landscape()
ws.set_paper(8)
ws.set_margins(left=0.45,right=0.45,bottom=0.5,top=0.5)
ws.print_area('A1:F28')
ws.hide_gridlines(0)
ws.center_horizontally()
ws.fit_to_pages(1,1)
ws.set_column('A:A',10)
ws.set_column('B:B',51)
ws.set_column('C:F',23)
ws.set_row(0,43)
title=wb.add_format(dict(bold=True,font_size=21,font_color='white',bg_color='#51298e',align='center',valign='vcenter'))
head=wb.add_format(dict(bold=True,font_size=12,font_color='white',bg_color='#7c60ad',align='center',valign='vcenter'))
date=wb.add_format(dict(num_format='dd.mm.yyyy'))
cash=wb.add_format(dict(num_format='#,##0.00 "₽"'))
pct=wb.add_format(dict(num_format='0.00%'))
ws.merge_range('A1:F1','Недельный план • Москва',title)
ws.set_row(1,25)
ws.write_row('A2',['№','Изделие','Дата','Тираж','Бюджет','Выполнено'],head)
for i in range(2,28):
    ws.write(i,0,i-1)
    ws.write(i,1,('Печать на баннере' if i%2 else 'Крепление рекламных конструкций')+' №'+str(i))
    ws.write_datetime(i,2,datetime(2025,12,i),date)
    ws.write(i,3,200*i)
    ws.write_formula(i,4,'=D'+str(i+1)+'*12.25',cash,200*i*12.25)
    ws.write(i,5,i/30,pct)
ws.write('K3','СЕКРЕТНАЯ ЯЧЕЙКА')
ws.write('B30','СТРОКА ПОСЛЕ ПЕЧАТИ')
ws.write('C5','СКРЫТО')
ws.set_row(4,20,None,{'hidden': True})
aux=wb.add_worksheet('Непечатный лист')
aux.write('A1','СКРЫТЫЙ ЛИСТ')
aux.hide()
aux=wb.add_worksheet('Реестр')
aux.set_paper(9)
aux.set_column('A:B',28)
aux.write_row('A1',['Смета','Код'],head)
aux.write('A2','Сварочные работы')
aux.write('B2',4802,wb.add_format(dict(num_format='000000')))
wb.close()
wb=xl.Workbook()
s=wb.active
s.title='Сводка с пробелами'
s.print_area='A1:C100'
s.print_title_rows='1:1'
s.page_setup.orientation='portrait'
s.column_dimensions['A'].width=24
s.column_dimensions['B'].width=36
s.column_dimensions['C'].width=18
s.column_dimensions['D'].hidden=True
s.append(['Повторяемый заголовок','Столбец 2','Столбец 3'])
for i in range(2,73): s.append(['План '+str(i),'Описание для печати',i,'за рамками'])
s.row_breaks.append(Break(id=20))
s['B62']='=SUM(C2:C30)'
wb.save(root/'Пустые формулы.xlsx')
wb=xlwt.Workbook()
s=wb.add_sheet('План')
s.portrait=False
s.paper_size_code=9
s.col(0).width=7100
s.col(1).width=7200
s.col(2).width=6400
s.write_merge(0,0,0,2,'Книга XLS',xlwt.easyxf('font: bold on, color white; pattern: pattern solid, fore_color blue; align: horiz center;'))
s.write(1,0,'дата выезда')
s.write(1,1,datetime(2026,1,8),xlwt.easyxf(num_format_str='DD.MM.YYYY'))
s.write(1,2,3465.00,xlwt.easyxf(num_format_str='#,##0.00'))
s.write(3,0,'скрытая строка')
s.row(3).hidden=True
s=wb.add_sheet('Список')
s.write(0,0,'Доставка')
wb.save(str(root/'Пример.xls'))
d=OpenDocumentSpreadsheet()
page=PageLayout(name='forprint')
page.addElement(PageLayoutProperties(pagewidth='29.7cm',pageheight='21cm',printorientation='landscape', margin='1cm'))
d.automaticstyles.addElement(page)
master=MasterPage(name='Default',pagelayoutname=page)
d.masterstyles.addElement(master)
header=Style(name='Header',family='table-cell')
header.addElement(TextProperties(color='#ffffff',fontweight='bold',fontsize='16pt'))
header.addElement(TableCellProperties(backgroundcolor='#339977'))
d.automaticstyles.addElement(header)
col=Style(name='Column',family='table-column')
col.addElement(TableColumnProperties(columnwidth='46mm'))
d.automaticstyles.addElement(col)
for idx in range(1,3):
    sheet=Table(name='Цех '+str(idx))
    row=TableRow()
    for _ in range(3): sheet.addElement(TableColumn(stylename=col))
    cell=TableCell(stylename=header,numbercolumnsspanned=3,valuetype='string')
    cell.addElement(P(text='Ведомость материалов №'+str(idx)))
    row.addElement(cell)
    row.addElement(CoveredTableCell(numbercolumnsrepeated=2))
    sheet.addElement(row)
    for t in range(1,9):
        row=TableRow()
        for v in ['Баннер №'+str(t),'Подготовка',str(3850*t)]:
            cell=TableCell(valuetype='string')
            cell.addElement(P(text=v))
            row.addElement(cell)
        sheet.addElement(row)
    d.spreadsheet.addElement(sheet)
d.save(str(root/'Каталог.ods'))
(root/'Реестр.csv').write_bytes(('Заказ;Стоимость;Адрес;Срок\n'+'\n'.join(f'{i};125,50;"Подрядчик {i}, Москва, ул. Садовая, дом 1";07.10.2027' for i in range(83))).encode('cp1251'))
(root/'Остатки.tsv').write_text('Строка\tВторая колонка\nГород\tМосква\nВыручка\t45000',encoding='utf-16')
with ZipFile(root/'Отказ.xlsx','w') as z:
    z.writestr('xl/workbook.xml','<!DOCTYPE r [<!ENTITY x "Данные">]><r>&x;</r>')
