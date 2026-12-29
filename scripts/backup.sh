#!/usr/bin/env bash
# Backup: copy every landed file (data/raw) from the server to this computer.
#
#     scripts/backup.sh <user@server> <project folder on the server> <backup folder on this computer>
#
# BMKG keeps no history, so these files are the only thing that cannot be downloaded again; the database is rebuilt
# from them (README, "Backup and restore"). This computer fetches them: the server has no access to the backup.
# Nothing is ever deleted from the backup, a file is saved only if its content is what its name says, and a file that
# is already there and whole is not touched.
set -euo pipefail
export LC_ALL=C  # one sort order for sort and comm
server=$1 project=$(printf %q "$2")
mkdir -p "$3/raw"
backup=$(cd "$3" && pwd)
remote=(ssh -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=15 "$server")

checksums() { (cd "$1" && find raw -type f -print0 | xargs -0r sha256sum | sort); }  # of every file in folder $1

new=$(mktemp -d "$backup/.new-XXXXXX")
trap 'rm -rf "$new"' EXIT

# ponytail: copies everything each time (6 MB compressed in December 2026); use rsync once that takes minutes
"${remote[@]}" "tar -C $project/data --exclude='*.tmp' -czf - raw" | tar -C "$new" -xzf -

# A file name ends with the first 12 characters of its content's SHA-256 (land() in src/quake/raw.py).
checksums "$new" > "$new/all"
awk '$0 ~ "_" substr($1, 1, 12) "\\.(json|xml)(\\.bad)?$"' "$new/all" > "$new/good"
[[ -s $new/good ]] || { echo "nothing to save on the server" >&2; exit 1; }

# Add what the backup does not have. Linked, not copied: a file appears whole or not at all, also when the power fails.
checksums "$backup" | comm -13 - "$new/good" | cut -c67- |
    (cd "$new" && xargs -rd '\n' cp --link --force --parents -t "$backup")
[[ -z $(checksums "$backup" | comm -13 - "$new/good") ]] || { echo "the backup is incomplete" >&2; exit 1; }

if ! cmp -s "$new/all" "$new/good"; then
    echo "damaged on the server, not saved:" >&2
    comm -23 "$new/all" "$new/good" | cut -c67- >&2
    exit 1
fi

# Tell the monitor (/status) that there is a new backup.
"${remote[@]}" "cd $project && docker compose exec -T db sh -c 'psql -q -v ON_ERROR_STOP=1 -U \$POSTGRES_USER -d \$POSTGRES_DB'" <<'SQL'
insert into raw.ingest_state (name, value) values ('backup', now())
on conflict (name) do update set value = excluded.value, set_at = now();
SQL
echo "$(date '+%F %T') saved: $(find "$backup/raw" -type f | wc -l) files in $backup"
