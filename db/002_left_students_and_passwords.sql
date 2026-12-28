alter table academy.students add column if not exists left_on text not null default '';
alter table academy.students add column if not exists left_reason text not null default '';
-- A roll number only has to be unique among current students.
alter table academy.students drop constraint if exists students_roll_no_standard_batch_key;
create unique index if not exists students_active_roll
    on academy.students (roll_no, standard, batch) where left_on = '';

-- Passwords changed inside the app (hashed). Delete a row to fall back to the Vercel password.
create table if not exists academy.users (
    role          text primary key,
    password_hash text not null,
    version       integer not null default 1
);
