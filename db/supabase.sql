-- Alpha Academy tables for Supabase.
-- They live in a private schema, so Supabase's public Data API cannot reach them.
create schema if not exists academy;

create table if not exists academy.students (
    id           serial primary key,
    roll_no      text not null,
    name         text not null,
    standard     text not null,
    batch        text not null default 'Morning',
    parent_phone text default '',
    unique (roll_no, standard, batch)
);

create table if not exists academy.attendance (
    id         serial primary key,
    student_id integer not null references academy.students(id) on delete cascade,
    att_date   text not null,
    lecture    text not null default 'General',
    status     text not null check (status in ('Present', 'Absent', 'Leave')),
    marked_by  text not null default '',
    marked_at  text not null default '',
    unique (student_id, att_date, lecture)
);

create index if not exists attendance_date_idx on academy.attendance (att_date);
