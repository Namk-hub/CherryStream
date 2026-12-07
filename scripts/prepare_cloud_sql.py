"""Convert a local MariaDB 13.1 dump into a cloud-compatible SQL file."""

import argparse
from pathlib import Path
import re


def clean_dump_for_cloud(sql_text, keep_triggers=False):
    """Strip root DEFINERs and duplicate numeric FK names (and optionally triggers)."""
    # 1. Remove MariaDB 13.1 numeric constraint names (`1`, `2`, ...) so each table gets unique FK names
    sql_text = re.sub(r"CONSTRAINT\s+`\d+`\s+(FOREIGN KEY)", r"\1", sql_text)

    # 2. Remove DEFINER clauses and convert view SQL SECURITY DEFINER -> INVOKER
    sql_text = re.sub(r"/\*!5001[37]\s+DEFINER=[^*]+\*/\s*", "", sql_text)
    sql_text = re.sub(r"DEFINER=`[^`]+`@`[^`]+`\s*", "", sql_text)
    sql_text = sql_text.replace("SQL SECURITY DEFINER", "SQL SECURITY INVOKER")

    if not keep_triggers:
        # 3. Strip trigger blocks (for hosts like Filess.io that disallow CREATE TRIGGER)
        sql_text = re.sub(
            r"(?:DELIMITER\s+;;\s*)?/\*!50003\s+CREATE\*/.*?TRIGGER\s+.*?END\s*\*/;;\s*(?:DELIMITER\s+;\s*)?",
            "",
            sql_text,
            flags=re.DOTALL | re.IGNORECASE,
        )
        sql_text = re.sub(
            r"CREATE\s+(?:DEFINER=\S+\s+)?TRIGGER\s+.*?END\s*;;",
            "",
            sql_text,
            flags=re.DOTALL | re.IGNORECASE,
        )

        # 4. Make add_to_playlist compute next position directly when trg_playlist_position is skipped
        sql_text = re.sub(
            r"INSERT\s+INTO\s+playlist_song\s*\(\s*playlist_id\s*,\s*song_id\s*\)\s*VALUES\s*\(\s*p_playlist\s*,\s*p_song\s*\)\s*;",
            (
                "INSERT INTO playlist_song (playlist_id, song_id, position) "
                "SELECT p_playlist, p_song, COALESCE(MAX(position), 0) + 1 "
                "FROM playlist_song WHERE playlist_id = p_playlist;"
            ),
            sql_text,
            flags=re.IGNORECASE,
        )
    return sql_text


def main():
    parser = argparse.ArgumentParser(
        description="Prepare a local mariadb-dump SQL file for cloud MariaDB/MySQL hosts."
    )
    parser.add_argument("input_sql", help="Path to local mariadb-dump SQL file (e.g. music_app_backup.sql)")
    parser.add_argument(
        "output_sql",
        nargs="?",
        default="music_app_cloud.sql",
        help="Path to write cleaned cloud SQL file (default: music_app_cloud.sql)",
    )
    parser.add_argument(
        "--keep-triggers",
        action="store_true",
        help="Keep CREATE TRIGGER blocks (use for hosts that allow triggers, such as Layerbase).",
    )
    args = parser.parse_args()

    src = Path(args.input_sql)
    dst = Path(args.output_sql)
    cleaned = clean_dump_for_cloud(
        src.read_text(encoding="utf-8"),
        keep_triggers=args.keep_triggers,
    )
    dst.write_text(cleaned, encoding="utf-8")
    print(f"Created cloud-ready SQL file: {dst}")


if __name__ == "__main__":
    main()
