"""Run an isolated web demo with generated messages and no access to MAILSEARCH_ROOT."""

import os
from datetime import datetime
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape
from zipfile import ZipFile

from mailsearch.api import Permission, _server


def docx(text):
    with BytesIO() as data:
        with ZipFile(data, "w") as archive:
            archive.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f"<w:body><w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p></w:body></w:document>",
            )
        return data.getvalue()


def build(root):
    def mail(day, user, subject, body, file=None, reply=None):
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = f"{user} <team{day}@example.org>"
        msg["To"] = "Проектный отдел <office@example.org>"
        msg["Date"] = datetime(2026, 12, day, 10, 30)
        msg["Message-ID"] = f"<letter{day}@example.org>"
        if reply:
            msg["In-Reply-To"] = f"<letter{reply}@example.org>"
        msg.set_content(body)
        if file:
            name, content = file
            if name.endswith(".docx"):
                msg.add_attachment(docx(content), maintype="application", subtype="octet-stream",
                                   filename=name)
            else:
                msg.add_attachment(content, filename=name)
        (root / f"letter-{day}.eml").write_bytes(msg.as_bytes())

    def document(day, name, text):
        path = root / name
        if name.endswith(".docx"):
            path.write_bytes(docx(text))
        else:
            path.write_text(text, encoding="utf-8")
        stamp = datetime(2026, 12, day).timestamp()
        os.utime(path, (stamp, stamp))

    mail(18, "Анна Смирнова", "Проект «Орион» — итоги встречи",
         "По проекту «Орион» согласовали план испытаний на декабрь. Криостат и гелий привезут в пятницу.\n\n"
         "Следующая встреча в понедельник в 11:00.")
    mail(16, "Михаил Волков", "Смета на оборудование",
         "Отправляю обновлённую смету. В отдельную строку вынес расходы на доставку.",
         ("Смета проекта «Орион».csv",
          "Согласованная смета на закупку оборудования и расходных материалов. "
          "Все цены указаны с учётом НДС.\nОборудование,Количество,Стоимость (руб.)\n"
          "Криостат,1,152000\nГелий,2,32000\nДоставка,1,8000"))
    mail(14, "Елена Соколова", "График поставок по проекту «Орион»",
         "Для проекта «Орион» заказали криостат и гелий. Можем принять их в лаборатории до конца недели? "
         "Со стороны склада всё готово.")
    mail(11, "Дмитрий Орлов", "Договор с поставщиком",
         "Поставщик подтвердил стоимость. Прошу проверить условия оплаты до четверга.",
         ("Договор поставки.docx",
          "По условиям договора для проекта «Орион» первую партию оборудования передадут заказчику "
          "после оплаты счёта. Срок поставки — пять рабочих дней."))
    mail(9, "Анна Смирнова", "Подготовка лаборатории",
         "Для испытаний по проекту «Орион» нам нужна вторая лаборатория. Бронь на декабрь подтверждена.")
    mail(7, "Алексей Петров", "Командировка в Казань",
         "В командировку едем вдвоём. Пришлите билеты и подтверждение бронирования гостиницы.")
    mail(6, "Елена Соколова", "Расходы на поездку", "Согласуйте суточные и расходы на проживание.")
    mail(5, "Анна Смирнова", "Отпуск в январе", "Согласован отпуск с 12 по 20 января.")
    mail(19, "Михаил Волков", "Готовность к испытаниям",
         "Вторую лабораторию проверили, всё готово. Подключение займёт два часа.", reply=18)
    document(17, "План работ — Орион.docx",
             "План работ на декабрь. Первый этап — подготовка площадки, второй — сборка и проверка "
             "системы охлаждения.\n\nОтветственные за монтаж и пусконаладку — инженеры лаборатории.")
    document(8, "Протокол испытаний.md",
             "Орион. Предварительные испытания прошли успешно. Результаты замеров температуры "
             "занесли в журнал лаборатории.")
    document(15, "Накладная № 142.txt",
             "Криостат и гелий поступили на склад. Получатель — лаборатория низких температур.")
    document(4, "Оформление поездок.txt",
             "Перед тем как отправиться в служебную поездку, оформите авансовый отчёт.")


def create_demo_app():
    temp = TemporaryDirectory(prefix="mailsearch-demo-")
    root = Path(temp.name).resolve()
    build(root)
    app = _server({None: Permission(root, editor=True)}, demo=True)
    app.state.demo_directory = temp
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_demo_app(), host="127.0.0.1", port=8765, access_log=False)
