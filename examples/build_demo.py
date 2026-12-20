"""Generate a small, entirely fictional offline mailbox."""

from email.message import EmailMessage
from pathlib import Path


def build(root: Path):
    root.mkdir(exist_ok=True, parents=True)
    for filename, subject, body in [
        ("travel.eml", "Командировка", "Согласовать командировку в филиал."),
        ("order.eml", "Приказ", "Направить инженера в служебную поездку."),
        ("leave.eml", "Отпуск", "Билеты и гостиница для семейного отдыха."),
        ("report.eml", "Отчёт", "Направляю документы во вложении."),
        ("launch.eml", "Орион", "По проекту Орион согласованы криостат и гелий."),
    ]:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg.set_content(body)
        if filename == "report.eml":
            msg.add_attachment("Суточные за три дня согласованы.", filename="расходы.txt")
        (root / filename).write_bytes(msg.as_bytes())
    for name, body in {
        "budget.txt": "Командировочные расходы на проживание.",
        "design.md": "Орион. Криостат и гелий поставят в среду.",
        "supply.txt": "Криостат и гелий доставлены на склад.",
        "balloons.txt": "Гелий для воздушных шаров.",
    }.items():
        (root / name).write_text(body, encoding="utf-8")


if __name__ == "__main__":
    folder = Path("demo-mail")
    if folder.exists():
        raise SystemExit("Папка demo-mail уже существует. Выберите пустой каталог.")
    build(folder)
    print("Создана папка demo-mail")
