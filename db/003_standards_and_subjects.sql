create table if not exists academy.options (
    kind text not null check (kind in ('standard', 'subject')),
    name text not null,
    primary key (kind, name)
);

insert into academy.options (kind, name)
select 'standard', s from unnest(array[
    'Standard 8', 'Standard 9', 'Standard 10', 'Standard 11 (Science)',
    'Standard 11 (Commerce)', 'Standard 12 (Science)', 'Standard 12 (Commerce)']) as s
on conflict do nothing;

insert into academy.options (kind, name)
select 'subject', 'General'
union select 'subject', lecture from academy.attendance
on conflict do nothing;
