"""Print sheet names and the top rows of an Excel file (xlsx via openpyxl, xls via xlrd).

usage: python3 -I inspect_xlsx.py FILE [ROWS] [SHEET_INDEX] [START_ROW]
"""
import sys


def rows_xlsx(path, sheet_idx, start, n):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    print("sheets:", wb.sheetnames)
    ws = wb.worksheets[sheet_idx]
    print("dims:", ws.max_row, ws.max_column)
    for i, row in enumerate(ws.iter_rows(min_row=start, max_row=start + n - 1, values_only=True), start):
        print(i, [c for c in row])


def rows_xls(path, sheet_idx, start, n):
    import xlrd
    wb = xlrd.open_workbook(path)
    print("sheets:", wb.sheet_names())
    ws = wb.sheet_by_index(sheet_idx)
    print("dims:", ws.nrows, ws.ncols)
    for i in range(start - 1, min(ws.nrows, start - 1 + n)):
        print(i + 1, ws.row_values(i))


if __name__ == "__main__":
    path = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    si = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    st = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    (rows_xls if path.lower().endswith(".xls") else rows_xlsx)(path, si, st, n)
