"""Print invoice PDFs at their physical size using the selected Windows printer."""
import os
import tempfile
import pymupdf as fitz
import win32con
import win32gui
import win32print
import win32ui
from PIL import Image, ImageWin

PAPERS = {'half': (2413, 1397), 'full': (2413, 2794), 'a4': (2100, 2970)}  # tenths of mm

def render_page(page, xdpi, ydpi, target_w, target_h, dot_matrix=False):
    # Match each printer axis to avoid resampling text to a different dot grid.
    x_render, y_render = min(xdpi, 300), min(ydpi, 300)
    pix = page.get_pixmap(matrix=fitz.Matrix(x_render / 72, y_render / 72), alpha=False, colorspace=fitz.csRGB)
    image = Image.frombytes('RGB', (pix.width, pix.height), pix.samples)
    if x_render == xdpi and y_render == ydpi and abs(image.width-target_w) <= 2 and abs(image.height-target_h) <= 2:
        # PDF point rounding can add a pixel; pad/crop rather than rescale the page.
        exact = Image.new('RGB', (target_w, target_h), 'white')
        exact.paste(image, (0, 0))
        image = exact
    if dot_matrix:
        # A solid black/white bitmap avoids Windows dithering grey text into dots.
        image = image.convert('L').point(lambda value: 255 if value >= 224 else 0, mode='1')
    return image

def printers():
    flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    names = sorted({entry[2] for entry in win32print.EnumPrinters(flags)})
    try:
        default = win32print.GetDefaultPrinter()
    except Exception:
        default = ''
    return {'names': names, 'default': default}

def print_pdf(path, printer, paper, left_mm=0):
    if paper not in PAPERS or not printer:
        raise ValueError('Pilih printer dan ukuran kertas terlebih dahulu.')
    try: left_mm = float(left_mm)
    except (TypeError, ValueError): raise ValueError('Geser ke kiri harus berupa angka dalam mm.')
    if not 0 <= left_mm <= 30: raise ValueError('Geser ke kiri harus antara 0 dan 30 mm.')
    width, height = PAPERS[paper]
    handle = win32print.OpenPrinter(printer)
    dc = None
    document = None
    started = False
    try:
        info = win32print.GetPrinter(handle, 2)
        settings = info['pDevMode']
        if settings is None:
            raise ValueError('Driver printer tidak menyediakan pengaturan kertas.')
        settings.Orientation = win32con.DMORIENT_PORTRAIT
        settings.Fields |= win32con.DM_ORIENTATION | win32con.DM_PAPERSIZE
        # Prefer a matching form advertised by the driver. Otherwise request a custom size.
        form = None
        try:
            ids = win32print.DeviceCapabilities(printer, info['pPortName'], win32con.DC_PAPERS)
            sizes = win32print.DeviceCapabilities(printer, info['pPortName'], win32con.DC_PAPERSIZE)
            form = next((code for code, size in zip(ids, sizes) if abs(size['x']-width) <= 5 and abs(size['y']-height) <= 5), None)
        except Exception:
            pass
        if form is not None:
            settings.PaperSize = form
            settings.Fields &= ~(win32con.DM_PAPERWIDTH | win32con.DM_PAPERLENGTH)
        else:
            settings.PaperSize = 0
            settings.PaperWidth, settings.PaperLength = width, height
            settings.Fields |= win32con.DM_PAPERWIDTH | win32con.DM_PAPERLENGTH
        result = win32print.DocumentProperties(0, handle, printer, settings, settings, win32con.DM_IN_BUFFER | win32con.DM_OUT_BUFFER)
        if result != 1:
            raise ValueError('Driver printer tidak menerima pengaturan kertas.')
        dc = win32ui.CreateDCFromHandle(win32gui.CreateDC('WINSPOOL', printer, settings))
        xdpi, ydpi = dc.GetDeviceCaps(win32con.LOGPIXELSX), dc.GetDeviceCaps(win32con.LOGPIXELSY)
        physical_w, physical_h = dc.GetDeviceCaps(win32con.PHYSICALWIDTH), dc.GetDeviceCaps(win32con.PHYSICALHEIGHT)
        xoffset, yoffset = dc.GetDeviceCaps(win32con.PHYSICALOFFSETX), dc.GetDeviceCaps(win32con.PHYSICALOFFSETY)
        if min(xdpi, ydpi, physical_w, physical_h) <= 0:
            raise ValueError('Driver tidak melaporkan ukuran kertas yang valid.')
        actual_w, actual_h = physical_w * 254 / xdpi, physical_h * 254 / ydpi
        if abs(actual_w-width) > 20 or abs(actual_h-height) > 20:
            raise ValueError('Driver printer tidak menerima ukuran ini. Atur ukuran kertas khusus di Printing Preferences printer, lalu coba lagi.')
        document = fitz.open(path)
        dc.StartDoc('Proforma Invoice')
        started = True
        model = (printer + ' ' + (info.get('pDriverName') or '')).upper().replace(' ', '').replace('-', '')
        dot_matrix = 'LX310' in model
        target_w, target_h = round(width * xdpi / 254), round(height * ydpi / 254)
        for page in document:
            image = render_page(page, xdpi, ydpi, target_w, target_h, dot_matrix)
            dc.StartPage()
            shift_x = round(left_mm * xdpi / 25.4)
            ImageWin.Dib(image).draw(dc.GetHandleOutput(), (-xoffset-shift_x, -yoffset, target_w-xoffset-shift_x, target_h-yoffset))
            dc.EndPage()
        dc.EndDoc()
        started = False
    finally:
        if started:
            try: dc.AbortDoc()
            except Exception: pass
        if document is not None: document.close()
        if dc is not None: dc.DeleteDC()
        win32print.ClosePrinter(handle)

def print_invoice(data, printer, paper, create_pdf, left_mm=0):
    fd, path = tempfile.mkstemp(prefix='nota-cetak-', suffix='.pdf')
    os.close(fd)
    try:
        create_pdf(data, path, paper)
        print_pdf(path, printer, paper, left_mm)
    finally:
        if os.path.exists(path): os.remove(path)
