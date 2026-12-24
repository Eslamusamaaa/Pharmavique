#!/usr/bin/env bash
# Copy people's data (accounts, saved medicines, conversations, radar history) from production into
# the backup database in the second Neon account. The weekly refresh rebuilds everything else, so
# this is the only data that cannot be read again.
#
#   SOURCE_URL=... TARGET_URL=... bash scripts/accounts_backup.sh      (both direct addresses)
#
# Production is only read. The backup is replaced in one transaction: when the restore fails, the
# backup of the day before stays. The dump goes from one database to the other through a pipe and
# is never written to a file, and nothing but table counts is printed: the logs are public.
set -euo pipefail
: "${SOURCE_URL:?the direct address of the production database}"
: "${TARGET_URL:?the direct address of the backup database}"
export SOURCE_URL TARGET_URL
SCHEMAS="identity watchlist assistant analytics recognition"
IMAGE="postgres:18@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328"

in_postgres() { docker run --rm -i -e SOURCE_URL -e TARGET_URL "$IMAGE" sh -c "$1" sh "${@:2}"; }

# A database that holds the catalog is not the backup one: most likely the two addresses are the
# same, and a restore would then replace the data it was meant to protect.
if [ "$(in_postgres 'psql "$TARGET_URL" -Atc "select count(*) from pg_namespace where nspname = \$\$catalog\$\$"')" != "0" ]; then
  echo "::error::the backup address points at a database that has a catalog: refused"
  exit 1
fi

selected="$(printf -- '--schema=%s ' $SCHEMAS)"
in_postgres "pg_dump \"\$SOURCE_URL\" $selected --clean --if-exists --no-owner --no-privileges" \
  | in_postgres 'psql "$TARGET_URL" -q -o /dev/null -v ON_ERROR_STOP=1 --single-transaction'

tables=0; empty=0
for schema in $SCHEMAS; do
  for table in $(in_postgres "psql \"\$SOURCE_URL\" -Atc \"select format('%I.%I', schemaname, tablename) from pg_tables where schemaname = '$schema'\""); do
    from="$(in_postgres 'psql "$SOURCE_URL" -Atc "select exists (select 1 from $1)"' "$table")"
    to="$(in_postgres 'psql "$TARGET_URL" -Atc "select exists (select 1 from $1)"' "$table")"
    tables=$((tables + 1))
    if [ "$from" = "t" ] && [ "$to" != "t" ]; then
      echo "::error::$table has rows in production and none in the backup"
      empty=$((empty + 1))
    fi
  done
done
echo "$tables tables copied, $empty missing their rows"
[ "$tables" -gt 0 ] && [ "$empty" -eq 0 ]
