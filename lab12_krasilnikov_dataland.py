import re
from pathlib import Path
from urllib.parse import quote

import matplotlib.pyplot as plt
import pandas as pd
import requests
from bs4 import BeautifulSoup

try:
    import dataland as dl
    HAS_DATALAND = True
except ImportError:
    HAS_DATALAND = False

    class _LocalDataLandFallback:
        @staticmethod
        def show(obj, title: str = ""):
            print(f"\n--- [Dataland show] {title} ---")
            if isinstance(obj, pd.DataFrame):
                print(obj.head(20).to_string(index=False))
            else:
                print(obj)

        @staticmethod
        def write(df: pd.DataFrame, connection: str, table: str, mode: str = "truncate"):
            print(
                f"[Dataland write -> {connection}.{table} (mode={mode})]: "
                f"{len(df)} строк готово к записи"
            )

        @staticmethod
        def set_var(name: str, value):
            print(f"[Dataland var] {name} = {value}")

    dl = _LocalDataLandFallback()


DATALAND_CONN_ALIAS = "dwh"
DATALAND_TARGET_TABLE = ""
DATALAND_WRITE_MODE = "truncate"

URLS = {
    "bvbinfo": "https://www.bvbinfo.com/player.asp?ID=10745",
    "wiki_ru": "https://ru.wikipedia.org/wiki/" + quote("Красильников, Вячеслав Борисович"),
    "volleybox": "https://volleybox.net/ru/vyacheslav-krasilnikov-p1108",
}

HEADERS = {
    "User-Agent": "Lab12StudentScraper/1.0 (student-lab@example.edu)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8",
}

OUTPUT_DIR = Path("lab12_dataland_output")


def fetch_html(url: str, timeout: int = 20) -> str:
    resp = requests.get(url, headers=HEADERS, timeout=timeout)
    resp.raise_for_status()
    if not resp.encoding or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = resp.apparent_encoding or "utf-8"
    return resp.text


def classify_metric(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ["рост", "height", "см", "cm", "кг", "weight", "родился", "birth"]):
        return "height_profile"
    if any(k in low for k in ["атак", "attack", "очк", "point", "побед", "win", "золот", "чемпион", "1-е место"]):
        return "attack"
    if any(k in low for k in ["блок", "block", "финал", "серебр", "бронз", "призёр", "призер", "2-е место", "3-е место"]):
        return "block"
    return "defense_serve"


def extract_numbers(text: str) -> list[float]:
    raw_nums = re.findall(r"(?<!\w)(\d+(?:[.,]\d+)?)(?!\w)", text)
    values = []
    for item in raw_nums:
        val = float(item.replace(",", "."))
        if not (2000 <= val <= 2030 and val.is_integer()):
            values.append(val)
    return values


def parse_page_records(html: str, source_name: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    container = soup.find("div", id="mw-content-text") or soup.body or soup
    records = []

    for t_idx, table in enumerate(container.find_all("table")):
        for tr in table.find_all("tr"):
            cells = [
                re.sub(r"\s+", " ", c.get_text(" ", strip=True))
                for c in tr.find_all(["th", "td"])
            ]
            cells = [c for c in cells if c]
            if len(cells) < 2:
                continue
            line = " | ".join(cells)
            if len(line) > 400:
                continue
            years = [int(y) for y in re.findall(r"\b(201\d|202\d)\b", line)]
            nums = extract_numbers(line)
            metric = classify_metric(line)
            val = nums[0] if nums else float(len(cells))

            for yr in (years if years else [None]):
                records.append(
                    {
                        "year": yr,
                        "source": source_name,
                        "element_type": f"table_{t_idx}",
                        "metric": metric,
                        "metric_value": val,
                        "text": line,
                    }
                )

    for el in container.find_all(["li", "p"]):
        txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
        if not txt or len(txt) < 15 or len(txt) > 350:
            continue
        years = [int(y) for y in re.findall(r"\b(201\d|202\d)\b", txt)]
        nums = extract_numbers(txt)
        if years or nums:
            metric = classify_metric(txt)
            val = nums[0] if nums else 1.0
            for yr in (years if years else [None]):
                records.append(
                    {
                        "year": yr,
                        "source": source_name,
                        "element_type": el.name,
                        "metric": metric,
                        "metric_value": val,
                        "text": txt,
                    }
                )

    return records


def build_dataset(urls: dict[str, str]) -> pd.DataFrame:
    all_rows = []
    for src_name, url in urls.items():
        try:
            html = fetch_html(url)
            page_rows = parse_page_records(html, src_name)
            all_rows.extend(page_rows)
        except requests.RequestException as exc:
            dl.show(f"{src_name}: {exc}", f"Ошибка загрузки {src_name}")
            all_rows.append(
                {
                    "year": None,
                    "source": src_name,
                    "element_type": "fetch_error",
                    "metric": "defense_serve",
                    "metric_value": 0.0,
                    "text": f"Источник недоступен при запросе: {exc}",
                }
            )

    df = pd.DataFrame(all_rows)
    df = df.drop_duplicates(subset=["year", "source", "metric", "text"]).reset_index(drop=True)
    df = df.sort_values(by=["metric", "year", "source"], na_position="last").reset_index(drop=True)
    return df


def build_and_show_four_charts(df: pd.DataFrame, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.sans-serif"] = "DejaVu Sans"
    plt.rcParams["axes.unicode_minus"] = False

    chart_specs = [
        (
            "height_profile",
            "01_growth_and_profile.png",
            "В. Красильников — рост и профиль",
            "Значение из записей профиля / таблиц",
            "#1e4e8c",
        ),
        (
            "attack",
            "02_attack_stats.png",
            "В. Красильников — атака",
            "Суммарное значение по записям (атака / очки / победы)",
            "#c53030",
        ),
        (
            "block",
            "03_block_stats.png",
            "В. Красильников — блок",
            "Суммарное значение по записям (блок / призовые места)",
            "#2f855a",
        ),
        (
            "defense_serve",
            "04_defense_serve_stats.png",
            "В. Красильников — защита и подача",
            "Суммарное значение по записям (защита / подача / турниры)",
            "#805ad5",
        ),
    ]

    saved = []
    for metric_key, filename, title, ylabel, color in chart_specs:
        sub = df[df["metric"] == metric_key].copy()
        fig, ax = plt.subplots(figsize=(10, 5))

        if sub.empty:
            ax.text(
                0.5,
                0.5,
                f"Нет записей для '{metric_key}'",
                ha="center",
                va="center",
                fontsize=11,
            )
            ax.set_axis_off()
        else:
            with_year = sub.dropna(subset=["year"]).copy()
            if not with_year.empty:
                with_year["year"] = with_year["year"].astype(int)
                agg = with_year.groupby("year")["metric_value"].sum()
                ax.bar(agg.index.astype(str), agg.values, color=color, edgecolor="#1a202c")
                ax.set_xlabel("Год")
                plt.xticks(rotation=45)
            else:
                agg = sub.groupby("source")["metric_value"].sum()
                ax.bar(agg.index.astype(str), agg.values, color=color, edgecolor="#1a202c")
                ax.set_xlabel("Источник")

            ax.set_ylabel(ylabel)

        ax.set_title(title)
        plt.tight_layout()

        out_path = out_dir / filename
        plt.savefig(out_path, dpi=150)

        try:
            dl.show(fig, title)
        except Exception:
            pass

        plt.close(fig)
        saved.append(out_path)

    return saved


def main() -> None:
    dataset = build_dataset(URLS)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUTPUT_DIR / "krasilnikov_stats_dataset.csv"
    dataset.to_csv(csv_path, index=False, encoding="utf-8-sig")

    dl.show(dataset.head(30), "Датасет: В. Красильников (пляжный волейбол)")
    dl.set_var("krasilnikov_rows_count", int(len(dataset)))

    if DATALAND_CONN_ALIAS and DATALAND_TARGET_TABLE:
        try:
            dl.write(dataset, DATALAND_CONN_ALIAS, DATALAND_TARGET_TABLE, mode=DATALAND_WRITE_MODE)
        except Exception as exc:
            dl.show(str(exc), "Предупреждение при dl.write")

    charts = build_and_show_four_charts(dataset, OUTPUT_DIR)
    summary = pd.DataFrame(
        {
            "metric": ["height_profile", "attack", "block", "defense_serve"],
            "chart_file": [p.name for p in charts],
            "rows_count": [
                int((dataset["metric"] == m).sum())
                for m in ["height_profile", "attack", "block", "defense_serve"]
            ],
        }
    )
    dl.show(summary, "Сводка по 4 графикам и метрикам")


if __name__ == "__main__":
    main()
