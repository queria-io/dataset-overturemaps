-- 初めて見えた日は最後に変わった日より後にならず、どちらもリリースの日より後にならない
select id
from {{ ref('place') }}
where last_changed_date < first_seen_date
    or last_changed_date > strptime(split_part(release, '.', 1), '%Y-%m-%d')::date
union all
-- 台帳とつながらない ID が 1% を超えたら、台帳かリリースの読み方を疑う
select 'unmatched'
from {{ ref('place') }}
having count(*) filter (where first_seen_date is null) > 0.01 * count(*)
