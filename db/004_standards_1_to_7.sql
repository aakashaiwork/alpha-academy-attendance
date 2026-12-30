-- Adds Standard 1 to 7 so Standards 1 to 12 are all available. Safe to run more than once.
insert into academy.options (kind, name)
select 'standard', 'Standard ' || n from generate_series(1, 7) as n
on conflict do nothing;
