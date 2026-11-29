#!/usr/bin/env bash
#
# Массовое переименование файлов заменой подстроки.
#
# Использование:
#   ./rename-bulk.sh <old> <new> [каталог] [--apply]
#
# По умолчанию работает в режиме dry-run (только показывает, что будет сделано).
# Чтобы реально переименовать — добавьте флаг --apply.
#
# Примеры:
#   ./rename-bulk.sh old new                 # dry-run в текущем каталоге
#   ./rename-bulk.sh old new --apply         # переименовать в текущем каталоге
#   ./rename-bulk.sh old new ./photos --apply
#   ./rename-bulk.sh .txt .md --apply        # сменить расширение (см. примечание ниже)

set -euo pipefail

usage() {
    cat <<EOF
Использование: $(basename "$0") <old> <new> [каталог] [--apply]

  <old>       подстрока, которую надо заменить
  <new>       на что заменить
  [каталог]   где искать (по умолчанию — текущий каталог, "." )
  --apply     реально переименовать (без флага — dry-run)

Примеры:
  $(basename "$0") old new
  $(basename "$0") old new --apply
  $(basename "$0") old new ./photos --apply
EOF
    exit 1
}

# --- разбор аргументов -------------------------------------------------------
[[ $# -lt 2 ]] && usage

OLD="$1"
NEW="$2"
shift 2

DIR="."
APPLY=0

for arg in "$@"; do
    case "$arg" in
        --apply) APPLY=1 ;;
        -h|--help) usage ;;
        *) DIR="$arg" ;;
    esac
done

if [[ -z "$OLD" ]]; then
    echo "Ошибка: <old> не может быть пустой строкой." >&2
    exit 1
fi

if [[ ! -d "$DIR" ]]; then
    echo "Ошибка: каталог '$DIR' не существует." >&2
    exit 1
fi

# --- настройки bash ----------------------------------------------------------
shopt -s nullglob   # пустой glob вместо буквального '*old*'
shopt -s globstar   # ** для рекурсии (bash >= 4)

# --- предпросмотр ------------------------------------------------------------
echo "Каталог : $DIR"
echo "Замена  : '$OLD' -> '$NEW'"
echo "Режим   : $([[ $APPLY -eq 1 ]] && echo 'ПРИМЕНИТЬ' || echo 'dry-run (ничего не меняется)')"
echo "----------------------------------------------------------------"

changed=0
skipped=0
conflicts=0

# рекурсивно, только файлы и каталоги, без захода в .git и т.п.
for f in "$DIR"/**/*"$OLD"*; do
    # только базовое имя и путь к нему
    base="$(basename -- "$f")"
    dirn="$(dirname -- "$f")"

    newbase="${base//"$OLD"/"$NEW"}"
    target="$dirn/$newbase"

    # имя не изменится (например, OLD == NEW)
    if [[ "$f" == "$target" ]]; then
        ((skipped++)) || true
        continue
    fi

    # цель уже существует — конфликт
    if [[ -e "$target" ]]; then
        echo "КОНФЛИКТ  $f  ->  $target  (цель существует, пропуск)"
        ((conflicts++)) || true
        continue
    fi

    if [[ $APPLY -eq 1 ]]; then
        mv -- "$f" "$target"
        echo "OK        $f  ->  $target"
    else
        echo "DRY-RUN   $f  ->  $target"
    fi
    ((changed++)) || true
done

echo "----------------------------------------------------------------"
echo "К переименованию: $changed | пропущено: $skipped | конфликтов: $conflicts"

if [[ $APPLY -eq 0 && $changed -gt 0 ]]; then
    echo
    echo "Это был dry-run. Запустите ту же команду с --apply, чтобы применить."
fi
