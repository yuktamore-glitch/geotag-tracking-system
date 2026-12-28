# Field study kit

The paper's results come only from simulation. This kit helps you test the trust interval with real phones.

**Before anyone starts:** ask your college whether the study needs ethics approval, and give every volunteer
[consent_form.md](consent_form.md) to read and sign. Both the form and this plan are drafts: have your guide check them.

## 1. Prepare
1. Give each volunteer a code (P1, P2, …) and a worker login with its **own vehicle name**, such as `STUDY P1`.
   Keep the list of names and codes on paper or in `study/private/`, which never goes to GitHub.
2. Copy `log_template.csv` to `study/private/log.csv`.
3. Check on each phone that `/track` says **Motion sensor: on**.

## 2. What to do on each day
**One behaviour per vehicle per day**, because the app judges a whole day. Each day needs a start photo, at least two visits with
photos and an end photo. Ride at least 30 minutes with plenty of turns.

| Behaviour in the log | What the volunteer does | Good result |
|---|---|---|
| `honest` | normal ride, page open, screen on | verified |
| `honest_poor_signal` | normal ride; the page is closed for 20–30 minutes on the way | unclear, never suspicious |
| `honest_no_sensor` | normal ride, motion sensor not allowed | verified or unclear |
| `phone_off` | normal ride, but the phone is off for half of the day | unclear |
| `old_photo` | normal ride, one visit uses a photo taken earlier at a place more than 1 km away | suspicious |
| `fake_gps` | phone stays at home, a mock-location app plays a route | suspicious |
| `replay_table` | as above, with a route that was really recorded before, phone on a table | suspicious |
| `replay_other_trip` | as above, while the volunteer travels somewhere else | suspicious (hard) |

- With mobile data off, the phone still saves its points and sends them later, so that is **not** missing evidence.
- `old_photo` needs a gallery photo that still has its location. The tracker opens the camera directly, so on some phones it can't be
  done: write down what happened.
- Mock-location apps need Android's developer options. Use a spare phone if possible, and switch the setting off afterwards.
- **Safety:** the driver never touches the phone while moving. Fix it in place first, or let a passenger handle it.

A useful start is 3–5 volunteers with 2 `honest` days, 1 `honest_poor_signal`, 1 `phone_off` and 2 dishonest days each.
That is enough to find mistakes, but too few to prove low error rates: with 0 wrong accusations in 15 honest days,
the true rate could still be about 20%.

## 3. Write the log on the same day
One line per vehicle and day. Dates as `YYYY-MM-DD` (Excel may change them: check after saving).
Write what **really** happened. If the plan failed, put `no` in `followed_plan` and explain it in `notes`: that day is left out and listed.
Fill in the log **before** looking at the verdict.

```
participant,vehicle,date,behaviour,followed_plan,phone,notes
P1,STUDY P1,2027-01-04,honest,yes,Android 15 / Chrome,
```

## 4. Analyse
```powershell
.venv\Scripts\python.exe research\field_study.py study\private\log.csv
```
It prints the verdicts per behaviour, the error rates with 95% intervals and the motion values of every day.

**If you change a limit in `trust.py` after seeing these results,** the same days can no longer test it. Collect new days for the final
numbers, and say so in the paper.
