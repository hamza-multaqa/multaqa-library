# -*- coding: utf-8 -*-
"""فحص سريع للبرنامج: الإصدارات، ومجلد البيانات، وتجربة عرض أول صفحة.

شغّله من ملف «تشخيص.bat». ما يغيّر أي شي، بس يطبع النتيجة ويحفظ صورة الصفحة.
"""
import sys
import traceback
from pathlib import Path

print('=' * 52)
print('فحص مكتبة الملتقى')
print('=' * 52)
print('بايثون:', sys.version.split()[0])
print('المسار:', sys.executable)

try:
    import importlib.metadata as meta
except Exception:
    meta = None
def version_of(*names):
    for name in names:
        try:
            return meta.version(name) if meta else '?'
        except Exception:
            continue
    return None


for shown, names in (('PySide6', ('PySide6-Essentials', 'PySide6')), ('pypdfium2', ('pypdfium2',)),
                     ('Pillow', ('Pillow',))):
    found = version_of(*names)
    print(f'  {shown}: {found if found else "غير مثبّت"}')

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))

folder = None
try:
    import store
    folder = store.current_folder()
    print('مجلد البيانات:', folder)
    print('موجود:', 'نعم' if Path(folder).is_dir() else 'لا')
except Exception as error:
    print('ما قدرنا نحدد مجلد البيانات:', error)

pdfs = []
if folder and Path(folder).is_dir():
    pdfs = sorted(Path(folder).glob('books/*/*.pdf'))
print('كتب منزّلة:', len(pdfs))

if not pdfs:
    print('ماكو كتاب منزّل، نزّل كتاب واحد من صفحة «تنزيل الكتب» وبعدها أعد الفحص.')
    try:
        input('\nاضغط Enter للإغلاق...')
    except Exception:
        pass
    raise SystemExit(0)

target = pdfs[0]
print('الكتاب المفحوص:', target.name, f'({target.stat().st_size / 1048576:.1f} م.ب)')

print('-' * 52)
print('١) قراءة الملف وفتحه بمحرّك PDF...')
document = None
try:
    import pypdfium2 as pdfium
    document = pdfium.PdfDocument(str(target))
    page = document[0]
    width, height = page.get_size()
    print(f'   نجح: {len(document)} صفحة، مقاس الصفحة {width:.0f}x{height:.0f}')
except Exception:
    print('   فشل:')
    traceback.print_exc()
    document = None

if document is not None:
    print('٢) تحويل الصفحة الأولى إلى صورة (بدون Pillow)...')
    try:
        bitmap = page.render(scale=800 / max(1.0, page.get_width()))
        out = here / 'نتيجة-الفحص.png'
        data = bytes(bitmap.buffer)
        print(f'   نجح: {bitmap.width}x{bitmap.height}، {len(data):,} بايت')
        try:
            bitmap.to_pil().save(out)
            print('   حفظنا صورة الصفحة:', out.name)
        except Exception:
            print('   (ما قدرنا نحفظ الصورة، بس الرسم نفسه نجح)')
    except Exception:
        print('   فشل:')
        traceback.print_exc()

    print('٣) تجربة نفس المسار اللي يستخدمه البرنامج...')
    try:
        from PySide6.QtWidgets import QApplication
        application = QApplication([])
        import main
        pix = main.page_pixmap(target, 0, 800)
        print('   ' + ('نجح: الصفحة ترسم داخل البرنامج' if not pix.isNull()
                       else 'فشل: البرنامج رجّع صفحة فارغة'))
    except Exception:
        print('   فشل:')
        traceback.print_exc()

log = None
try:
    log = Path(store.APP_HOME) / 'errors.log'
except Exception:
    pass
if log and log.is_file():
    print('-' * 52)
    print('آخر الأخطاء المسجّلة:', log)
    print('\n'.join(log.read_text(encoding='utf-8', errors='replace').splitlines()[-25:]))
else:
    print('-' * 52)
    print('ماكو أخطاء مسجّلة.')

print('=' * 52)
try:
    input('صوّر هذي الشاشة وابعتها. اضغط Enter للإغلاق...')
except Exception:
    pass
