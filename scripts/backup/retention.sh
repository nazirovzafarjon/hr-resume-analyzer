#!/usr/bin/env bash
# Grandfather-father-son retention for backup sets, sourced by the backup
# scripts (bash, or busybox sh in the postgres image).
#
#   prune_backups <dir> <prefix>
#
# A backup set is every file named <prefix>_YYYYMMDD_HHMMSS<suffix> with the
# same timestamp (the archive, its .sha256, an .enc copy, ...). Walking from
# the newest set, a set is kept when it is
#   - the newest one (never delete the only good backup),
#   - younger than RETENTION_DAYS days                       (daily),
#   - the newest of its ISO week, younger than RETENTION_WEEKS weeks  (weekly),
#   - the newest of its month, younger than RETENTION_MONTHS months   (monthly);
# every other set is deleted. RETENTION_NOW (epoch seconds) replaces the
# current time in tests.

prune_backups() {
    _dir=$1
    _prefix=$2
    _days=${RETENTION_DAYS:-7}
    _weeks=${RETENTION_WEEKS:-4}
    _months=${RETENTION_MONTHS:-3}
    _now=${RETENTION_NOW:-$(date -u +%s)}
    _seen_weeks=" "
    _seen_months=" "
    _newest=yes
    _kept=0
    _deleted=0

    for _set in $(find "$_dir" -maxdepth 1 -type f -name "${_prefix}_*" \
                    | sed -n "s|^.*/\(${_prefix}_[0-9]\{8\}_[0-9]\{6\}\).*\$|\1|p" \
                    | sort -u -r); do
        _stamp=${_set#"${_prefix}_"}
        _ymd=${_stamp%%_*}
        _day="$(echo "$_ymd" | cut -c1-4)-$(echo "$_ymd" | cut -c5-6)-$(echo "$_ymd" | cut -c7-8)"
        if ! _epoch=$(date -u -d "$_day" +%s 2>/dev/null); then
            echo "  retention: skipping $_set (unreadable date)"
            continue
        fi
        _age=$(( (_now - _epoch) / 86400 ))
        _week=$(date -u -d "$_day" +%G-%V)
        _month=$(echo "$_ymd" | cut -c1-6)

        _keep=$_newest
        _newest=no
        [ "$_age" -lt "$_days" ] && _keep=yes
        case "$_seen_weeks" in
            *" $_week "*) ;;
            *) _seen_weeks="$_seen_weeks$_week "
               [ "$_age" -lt $((_weeks * 7)) ] && _keep=yes ;;
        esac
        case "$_seen_months" in
            *" $_month "*) ;;
            *) _seen_months="$_seen_months$_month "
               [ "$_age" -lt $((_months * 31)) ] && _keep=yes ;;
        esac

        if [ "$_keep" = yes ]; then
            _kept=$((_kept + 1))
        else
            find "$_dir" -maxdepth 1 -type f -name "${_set}*" -exec rm -f {} +
            _deleted=$((_deleted + 1))
        fi
    done
    echo "  retention: kept $_kept, deleted $_deleted backup set(s) of ${_prefix}" \
         "(${_days} daily, ${_weeks} weekly, ${_months} monthly)"
}
