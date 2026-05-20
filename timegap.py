#!/usr/bin/env python3
import argparse
import sys
from datetime import datetime, timedelta
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from colorama import Fore, Back, Style, init as colorama_init

colorama_init(autoreset=True)

C_HEADER  = Style.BRIGHT + Fore.CYAN
C_INFO    = Fore.CYAN
C_COL     = Fore.WHITE
C_GAP     = Fore.YELLOW
C_DUR     = Fore.MAGENTA
C_ROW     = Fore.BLUE
C_WARN    = Fore.YELLOW
C_ERR     = Fore.RED
C_SUM     = Style.BRIGHT + Fore.GREEN
C_SAVED   = Fore.GREEN
C_RESET   = Style.RESET_ALL


@dataclass
class Gap:
    start_ts: datetime
    end_ts: datetime
    duration: timedelta
    start_row: int
    end_row: int


def fmt_duration(td: timedelta) -> str:
    total = int(td.total_seconds())
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h}h")
    if m or h:
        parts.append(f"{m}m")
    parts.append(f"{s}s")
    return " ".join(parts)


def load_excel(path: str) -> pd.DataFrame:
    try:
        df = pd.read_excel(path, sheet_name=0, dtype=str, header=0)
        print(f"{C_INFO}Loaded:{C_RESET} {path}  "
              f"({len(df)} rows, {len(df.columns)} columns, first sheet only)")
        return df
    except FileNotFoundError:
        print(f"{C_ERR}[ERROR] File not found: {path}{C_RESET}")
        sys.exit(1)
    except Exception as e:
        print(f"{C_ERR}[ERROR] Could not read file: {e}{C_RESET}")
        sys.exit(1)


def detect_timestamp_columns(df: pd.DataFrame) -> list[str]:
    """Return columns where ≥50% of non-null values parse as yyyy-mm-dd HH:mm:ss."""
    candidates = []
    for col in df.columns:
        series = df[col].dropna()
        if series.empty:
            continue
        parsed = pd.to_datetime(series, format="%Y-%m-%d %H:%M:%S", errors="coerce")
        if parsed.notna().mean() >= 0.5:
            candidates.append(col)
    return candidates


def show_column_menu(df: pd.DataFrame, ts_candidates: list[str]) -> list[str]:
    print(f"\n{C_HEADER}=== Available columns ==={C_RESET}")
    for i, col in enumerate(df.columns, 1):
        marker = f"{Fore.GREEN}[ts]{C_RESET}" if col in ts_candidates else "    "
        print(f"  {C_COL}{i:>3}.{C_RESET} {marker} {col}")
    print(f"\n{C_INFO}Hint: columns marked {Fore.GREEN}[ts]{C_RESET} look like timestamps.")
    print(f"{C_INFO}Enter column numbers or names separated by commas (e.g. 1,3 or \"Start Time\"):{C_RESET}")

    while True:
        raw = input("> ").strip()
        if not raw:
            print(f"{C_WARN}[WARN] No selection — please enter at least one column.{C_RESET}")
            continue
        selected = []
        bad = []
        for part in raw.split(","):
            part = part.strip().strip('"').strip("'")
            if part.isdigit():
                idx = int(part) - 1
                if 0 <= idx < len(df.columns):
                    selected.append(df.columns[idx])
                else:
                    bad.append(part)
            elif part in df.columns:
                selected.append(part)
            else:
                bad.append(part)
        if bad:
            print(f"{C_ERR}[ERROR] Unrecognised: {', '.join(bad)}{C_RESET}")
            continue
        if not selected:
            print(f"{C_WARN}[WARN] No valid columns selected.{C_RESET}")
            continue
        return selected


def parse_timestamps(series: pd.Series, col_name: str) -> pd.Series:
    parsed = pd.to_datetime(series, format="%Y-%m-%d %H:%M:%S", errors="coerce")
    bad_mask = series.notna() & parsed.isna()
    for idx in series[bad_mask].index:
        excel_row = idx + 2
        print(f"{C_WARN}[WARN] Row {excel_row}: cannot parse timestamp "
              f"\"{series[idx]}\" in column \"{col_name}\" — skipping.{C_RESET}")
    return parsed


def find_gaps(series: pd.Series, col_name: str, min_gap_minutes: int) -> list[Gap]:
    valid = series.dropna()
    if valid.empty:
        return []

    sorted_idx = valid.sort_values().index
    if not valid.index.equals(sorted_idx):
        print(f"{C_WARN}[WARN] Column \"{col_name}\" is not sorted chronologically — "
              f"sorting automatically.{C_RESET}")

    sorted_vals = valid.loc[sorted_idx]
    min_delta = timedelta(minutes=min_gap_minutes)
    gaps = []

    for i in range(len(sorted_vals) - 1):
        ts_a = sorted_vals.iloc[i]
        ts_b = sorted_vals.iloc[i + 1]
        row_a = sorted_vals.index[i] + 2
        row_b = sorted_vals.index[i + 1] + 2
        delta = ts_b - ts_a
        if delta >= min_delta:
            gaps.append(Gap(
                start_ts=ts_a.to_pydatetime(),
                end_ts=ts_b.to_pydatetime(),
                duration=delta.to_pytimedelta(),
                start_row=row_a,
                end_row=row_b,
            ))
    return gaps


def print_gaps(col_name: str, gaps: list[Gap], total_valid_rows: int, min_gap: int) -> None:
    print(f"\n{C_HEADER}=== Column: \"{col_name}\" (min gap: {min_gap} min) ==={C_RESET}")
    if not gaps:
        print(f"{C_SUM}  No gaps found.{C_RESET}")
        return
    for i, g in enumerate(gaps, 1):
        print(
            f"  {C_GAP}Gap {i}:{C_RESET}  "
            f"{g.start_ts}  {C_INFO}→{C_RESET}  {g.end_ts}"
        )
        print(
            f"  {' ' * 8}{C_DUR}Duration: {fmt_duration(g.duration)}{C_RESET}  "
            f"{C_ROW}Rows {g.start_row} → {g.end_row}{C_RESET}"
        )


def print_summary(col_name: str, gaps: list[Gap]) -> None:
    if not gaps:
        return
    largest = max(g.duration for g in gaps)
    avg_secs = sum(g.duration.total_seconds() for g in gaps) / len(gaps)
    avg = timedelta(seconds=avg_secs)
    print(
        f"\n  {C_SUM}Summary:{C_RESET} "
        f"{C_SUM}{len(gaps)} gap(s) found{C_RESET}  |  "
        f"Largest: {fmt_duration(largest)}  |  "
        f"Average: {fmt_duration(avg)}"
    )


def build_report_text(
    excel_path: str,
    min_gap: int,
    results: list[tuple[str, list[Gap], int]],
) -> str:
    lines = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines.append(f"TimeGap Report — generated {now}")
    lines.append(f"File: {excel_path}  |  Min gap: {min_gap} min")
    lines.append("=" * 56)

    for col_name, gaps, total_valid in results:
        lines.append(f'\nColumn: "{col_name}"')
        if not gaps:
            lines.append("  No gaps found.")
        else:
            for i, g in enumerate(gaps, 1):
                lines.append(f"  Gap {i}:  {g.start_ts}  →  {g.end_ts}")
                lines.append(
                    f"           Duration: {fmt_duration(g.duration)}"
                    f"   |  Rows {g.start_row} → {g.end_row}"
                )
            largest = max(g.duration for g in gaps)
            avg_secs = sum(g.duration.total_seconds() for g in gaps) / len(gaps)
            avg = timedelta(seconds=avg_secs)
            lines.append(
                f"\n  Summary: {len(gaps)} gap(s) found | "
                f"Largest: {fmt_duration(largest)} | "
                f"Average: {fmt_duration(avg)}"
            )
        lines.append("=" * 56)

    return "\n".join(lines) + "\n"


def prompt_file() -> str:
    print(f"{C_INFO}Enter the path to the Excel file:{C_RESET}")
    while True:
        path = input("> ").strip().strip('"')
        if path:
            return path
        print(f"{C_WARN}[WARN] Path cannot be empty.{C_RESET}")


def prompt_min_gap() -> int:
    print(f"{C_INFO}Enter the minimum gap to detect (in minutes):{C_RESET}")
    while True:
        raw = input("> ").strip()
        if raw.isdigit() and int(raw) > 0:
            return int(raw)
        print(f"{C_WARN}[WARN] Please enter a positive integer.{C_RESET}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Find timegaps in an Excel timeline."
    )
    parser.add_argument("excel_file", nargs="?", help="Path to the Excel file")
    parser.add_argument("-c", "--column", nargs="+", metavar="COL",
                        help="Column name(s) to analyse")
    parser.add_argument("-m", "--min-gap", type=int, metavar="MINUTES",
                        help="Minimum gap size in minutes")
    parser.add_argument("-o", "--output", metavar="FILE",
                        help="Path for the report file (default: <excel_stem>_timegap_report.txt)")
    args = parser.parse_args()

    print(f"\n{C_HEADER}{'=' * 48}")
    print(f"  TimeGap Finder")
    print(f"{'=' * 48}{C_RESET}\n")

    excel_path = args.excel_file or prompt_file()
    df = load_excel(excel_path)

    ts_candidates = detect_timestamp_columns(df)

    if args.column:
        # Validate provided columns
        selected_cols = []
        for c in args.column:
            if c in df.columns:
                selected_cols.append(c)
            else:
                print(f"{C_ERR}[ERROR] Column \"{c}\" not found — "
                      f"falling back to interactive selection.{C_RESET}")
                selected_cols = []
                break
        if not selected_cols:
            selected_cols = show_column_menu(df, ts_candidates)
    else:
        selected_cols = show_column_menu(df, ts_candidates)

    min_gap = args.min_gap if args.min_gap and args.min_gap > 0 else prompt_min_gap()

    report_path = args.output or (
        str(Path(excel_path).stem) + "_timegap_report.txt"
    )

    results: list[tuple[str, list[Gap], int]] = []

    for col in selected_cols:
        parsed = parse_timestamps(df[col], col)
        valid_count = parsed.notna().sum()
        gaps = find_gaps(parsed, col, min_gap)
        print_gaps(col, gaps, valid_count, min_gap)
        print_summary(col, gaps)
        results.append((col, gaps, valid_count))

    report_text = build_report_text(excel_path, min_gap, results)
    try:
        Path(report_path).write_text(report_text, encoding="utf-8")
        print(f"\n{C_SAVED}Report saved → {report_path}{C_RESET}")
    except Exception as e:
        print(f"{C_ERR}[ERROR] Could not save report: {e}{C_RESET}")

    print(f"\n{C_HEADER}{'=' * 48}{C_RESET}\n")


if __name__ == "__main__":
    main()
