"""Builds paper/trust_interval_paper.docx (IEEE conference layout). Numbers in tables come from research/results.json."""

import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(os.path.dirname(HERE), "research")
R = json.load(open(os.path.join(RES, "results.json")))
MO = json.load(open(os.path.join(RES, "motion_results.json")))["rates"]
Q = [str(q) for q in R["loss"]]
HONEST = ["honest", "honest_glitchy", "honest_no_speed"]
TRACE = ["constant_mock", "teleport", "replay", "old_photo", "remote_visit"]


def pct(m, kinds, x="suspicious", qs=Q):
    return 100 * sum(R["rates"][m][k][q][x] for k in kinds for q in qs) / len(kinds) / len(qs)


# ---------------------------------------------------------------- system figure
def system_figure():
    plt.rcParams.update({"font.family": "Times New Roman", "font.size": 7})
    fig, ax = plt.subplots(figsize=(3.4, 2.4))
    ax.set(xlim=(0, 100), ylim=(0, 76))
    ax.axis("off")

    def box(x, y, w, h, text, fc="#ffffff"):
        ax.add_patch(plt.Rectangle((x, y), w, h, fc=fc, ec="#191919", lw=0.8))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", linespacing=1.25)

    def arrow(a, b):
        ax.annotate("", b, a, arrowprops=dict(arrowstyle="-|>", lw=0.8, color="#191919", shrinkA=0, shrinkB=0))
    box(1, 56, 42, 18, "Phone browser\nGPS, speed, photos, visits", "#e8f1fc")
    box(57, 56, 42, 18, "Server\nlogin decides the vehicle", "#e8f1fc")
    box(1, 29, 42, 17, "Seven checks\neach gives (g, f)")
    box(57, 29, 42, 17, "Coverage c\ntime and visits heard")
    box(20, 3, 60, 17, "Combine, then scale g by c\ninterval [low, high] and verdict", "#e8f1fc")
    arrow((43, 65), (57, 65))
    ax.text(50, 68, "queue", ha="center", fontsize=7)
    arrow((78, 56), (78, 46))
    ax.plot([70, 70, 22], [56, 51, 51], color="#191919", lw=0.8)
    arrow((22, 51), (22, 46))
    arrow((30, 29), (30, 20))
    arrow((70, 29), (70, 20))
    fig.savefig(os.path.join(HERE, "fig_system.png"), dpi=400, bbox_inches="tight", pad_inches=0.02)


# ---------------------------------------------------------------- document helpers
doc = Document()
st = doc.styles["Normal"]
st.font.name, st.font.size = "Times New Roman", Pt(10)
st.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
st.paragraph_format.line_spacing = 1.0
st.paragraph_format.space_after = st.paragraph_format.space_before = Pt(0)


def margins(s):
    s.page_width, s.page_height = Inches(8.5), Inches(11)
    s.top_margin, s.bottom_margin, s.left_margin, s.right_margin = Inches(0.75), Inches(1), Inches(0.625), Inches(0.625)


def columns(s, n):
    c = s._sectPr.find(qn("w:cols"))
    if c is None:
        c = OxmlElement("w:cols")
        s._sectPr.append(c)
    c.set(qn("w:num"), str(n))
    c.set(qn("w:space"), "360")


def para(text, size=10, align=AL.JUSTIFY, indent=0.14, after=0, before=0, bold=False, italic=False, lead=None, keep=False):
    p = doc.add_paragraph()
    p.alignment = align
    f = p.paragraph_format
    f.first_line_indent, f.space_after, f.space_before, f.keep_with_next = Inches(indent), Pt(after), Pt(before), keep
    if lead:
        r = p.add_run(lead)
        r.font.size, r.bold, r.italic = Pt(size), bold, True
    for i, part in enumerate(text.split("*")):       # *word* = italic
        r = p.add_run(part)
        r.font.size, r.bold, r.italic = Pt(size), bold, italic or i % 2 == 1
    return p


def heading(text, level=1):
    p = doc.add_paragraph(style=f"Heading {level}")
    r = p.add_run(text)
    r.font.name, r.font.size, r.font.color.rgb, r.bold = "Times New Roman", Pt(10), RGBColor(0, 0, 0), False
    r._element.rPr.rFonts.set(qn("w:ascii"), "Times New Roman")
    r._element.rPr.rFonts.set(qn("w:hAnsi"), "Times New Roman")
    r.italic, r.font.small_caps = level == 2, level == 1
    p.alignment = AL.CENTER if level == 1 else AL.LEFT
    p.paragraph_format.space_before, p.paragraph_format.space_after = Pt(9 if level == 1 else 6), Pt(4 if level == 1 else 3)


M = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
T = lambda s: f"<m:r><m:t xml:space=\"preserve\">{s}</m:t></m:r>"   # noqa: E731
SUB = lambda a, b: f"<m:sSub><m:e>{T(a)}</m:e><m:sub>{T(b)}</m:sub></m:sSub>"   # noqa: E731
FRAC = lambda a, b: f"<m:f><m:num>{a}</m:num><m:den>{b}</m:den></m:f>"   # noqa: E731


def equation(xml, number):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(5)
    p.paragraph_format.tab_stops.add_tab_stop(Inches(1.72), 1)
    p.paragraph_format.tab_stops.add_tab_stop(Inches(3.45), 2)
    p.add_run("\t")
    p._p.append(parse_xml(f"<m:oMath {M}>{xml}</m:oMath>"))
    p.add_run(f"\t({number})")


def figure(path, caption, alt):
    p = doc.add_paragraph()
    p.alignment, p.paragraph_format.space_before, p.paragraph_format.keep_with_next = AL.CENTER, Pt(8), True
    shape = p.add_run().add_picture(path, width=Inches(3.35))
    shape._inline.docPr.set("descr", alt)
    para(caption, 8, AL.JUSTIFY, 0, after=8, before=3)


def table(number, title, rows, widths, note=None):
    para(f"TABLE {number}", 8, AL.CENTER, 0, before=8, keep=True)
    p = para(title, 8, AL.CENTER, 0, after=3, keep=True)
    for r in p.runs:
        r.font.small_caps = True
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.alignment, t.autofit = 1, False
    borders = "".join(f'<w:{s} w:val="single" w:sz="6" w:color="000000"/>' for s in ("top", "bottom"))
    t._tbl.tblPr.append(parse_xml(f'<w:tblBorders xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">{borders}</w:tblBorders>'))
    for i, row in enumerate(rows):
        t.rows[i]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for j, text in enumerate(row):
            c = t.cell(i, j)
            c.width = Inches(widths[j])
            q = c.paragraphs[0]
            q.alignment = AL.LEFT if j == 0 or not str(text)[:1].isdigit() and i else AL.CENTER if i else AL.LEFT if j == 0 else AL.CENTER
            q.paragraph_format.keep_with_next = i < len(rows) - 1 or bool(note)
            r = q.add_run(str(text))
            r.font.size, r.bold = Pt(8), i == 0
            if i == 0:
                c._tc.get_or_add_tcPr().append(parse_xml('<w:tcBorders xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:bottom w:val="single" w:sz="4" w:color="000000"/></w:tcBorders>'))
    para(note or "", 7.5, AL.LEFT, 0, after=8, before=2)


# ---------------------------------------------------------------- content
system_figure()
margins(doc.sections[0])
para("Missing Is Not Fake: Trust Intervals for Verifying Field Visits from Smartphone Evidence with Signal Loss", 22, AL.CENTER, 0, after=10)
para("[Author Name]", 11, AL.CENTER, 0)
para("[Department], [Institution]", 10, AL.CENTER, 0, italic=True)
para("[City, Country] · [email]", 10, AL.CENTER, 0, after=12)
s = doc.add_section(WD_SECTION.CONTINUOUS)
margins(s)
columns(doc.sections[0], 1)
columns(s, 2)

para("Companies that pay field staff by distance and visits rely on evidence from the worker’s own phone. That evidence can be "
     "forged, and it is often incomplete because the phone loses signal. A system that treats silence as cheating accuses honest "
     "workers; one that ignores silence clears days it never observed. We present a trust interval that keeps these cases apart. "
     "Seven explainable checks on GPS tracks, proof photos and logged visits each assign belief to *genuine*, *fake* or *unknown*. "
     "Dempster’s rule combines them, and the belief in *genuine* is then scaled by the share of the day that was observed. "
     "The result is a verdict of *verified*, *unclear* or *suspicious*. In a simulation of 8,000 unseen days with up to 60% signal loss, "
     f"the method accused none of 2,400 honest days, while a rule that raises any warning accused {pct('any_warning', HONEST):.1f}%. "
     f"It marked every day with a long switched-off period as unclear, where a trained classifier cleared {pct('classifier', ['phone_off'], 'verified'):.1f}% of them. "
     "An eighth check, which compares the route with a three-number summary from the phone’s motion sensors, caught every noisy route replay with the phone lying still and 67% of those made during another trip, all missed by the first seven; it does not help when the sensor is refused or its data forged. "
     "The price is that honest days with much signal loss stay unclear. The method runs in a working web application and needs no "
     "special hardware or installed app.", 9, indent=0.14, bold=True, lead="Abstract—", after=4)
para("Dempster–Shafer theory, field workforce, GPS spoofing, location verification, missing data, trust", 9, bold=True, lead="Index Terms—", after=2)

heading("I. Introduction")
para("Field marketing, delivery and service staff often report their own travel, and employers pay for the distance. A phone can record the "
     "route, but the worker controls that phone. Free apps can replace its GPS position, an old photo can be sent again, and the phone can "
     "simply be switched off.")
para("The opposite problem matters just as much. Phones lose signal in basements and rural areas, and mobile browsers stop location updates when the "
     "screen locks. An honest day can therefore contain long silent periods. Systems that reduce all evidence to one score must decide what "
     "silence means: counting it against the worker is unfair, and ignoring it lets anyone hide by switching the phone off.")
para("We argue that this choice should not be made. *Missing* evidence and *contradictory* evidence are different findings and should reach the "
     "manager as different answers. This paper makes three contributions:")
for i, t in enumerate(["a trust interval for a field day, in which contradiction lowers the interval and missing evidence widens it, using a coverage "
                       "factor that lets evidence vouch only for the part of the day that was observed;",
                       "explainable checks that need only what a normal web page can collect, including a motion check that never sends raw sensor data, implemented in a working application; and",
                       "a reproducible simulation of honest and dishonest behaviours, including attacks that the method cannot detect."], 1):
    p = para(f"{i})  {t}", indent=-0.2)
    p.paragraph_format.left_indent = Inches(0.34)

heading("II. Related Work")
para("*Location cheating.* He et al. [1] showed that users of a location-based social network could cheat at large scale. Honeypot venues [2] "
     "and crowd-sensed check-in data [3] were proposed as defences. These works judge single check-ins, not a whole working day.")
para("*Location proofs.* Saroiu and Wolman [4] proposed proofs issued by wireless infrastructure. Hasan and Burns [5] protect the order of a "
     "location history with witnesses, and ProLoc [6] checks reported locations afterwards using radio contacts. They give stronger guarantees than our "
     "method, but they need infrastructure or cooperating devices nearby.")
para("*Spoofing detection.* DeepPOSE [7] compares GPS with a path rebuilt from motion sensors, and Narain et al. [8] study the security of tracking systems that combine GPS with inertial sensors. Liu and Papadimitratos [9] cross-check satellite, "
     "network and sensor positions. Sharma et al. [10] detect anomalous trajectories with a physics-informed diffusion model. Comparing GPS with motion sensors is therefore established; Section VI adapts it to a web page that sends no raw sensor data.")
para("*Evidence theory.* Dempster–Shafer theory [11] can represent ignorance explicitly. Tao et al. [12] use it to fuse detectors of satellite-signal "
     "spoofing, and Qin et al. [13] use it to find anomalous taxi routes. Using this theory for spoofing is therefore not new. What we did not find "
     "in our search is a method that uses the unknown part to separate silence from contradiction in field-visit records, or that reports it as a separate verdict.")

heading("III. System and Threat Model")
para("Fig. 1 shows the system. The worker logs in on a web page, starts the day with a photo, and the page sends a GPS point at least every 30 s or "
     "after 25 m. Points are queued on the phone when it is offline and keep their original time, so a late upload is not a gap. A gap is a "
     "period of at least 10 min for which no point ever exists. The vehicle is taken from the login, so a worker cannot record as somebody else.")
figure(os.path.join(HERE, "fig_system.png"), "Fig. 1.  From phone evidence to a trust interval.",
       "Block diagram: phone browser sends evidence to the server; seven checks and a coverage factor are combined into an interval and verdict.")
para("The attacker is the worker, who can replace the GPS position, replay earlier data, send old photos, call the server directly and switch the phone off. "
     "The server and the manager are trusted. Two workers who exchange phones are outside our scope.")

heading("IV. Trust Interval")
heading("A. Checks", 2)
para("Each check *i* returns a belief that the day is genuine, *g*, and a belief that it is fake, *f*, with *g* + *f* ≤ 1. The rest, "
     "*u* = 1 − *g* − *f*, is unknown. A check with nothing to judge is left out, which equals *u* = 1. Table I lists the checks. Passing a check is weak support, because "
     "a careful attacker passes it too. Failing one is strong evidence. The value of *f* rises linearly between the two limits shown.")
table("I", "The Seven Checks", [
    ["Check", "Fake belief rises when", "g", "max f"],
    ["Speed", "reported speed differs from the distance moved (50–90%)", "0.35", "0.85"],
    ["Signal", "one accuracy value is repeated (80–98% of points)", "0.20", "0.60"],
    ["Teleport", "a jump above 200 km/h does not come back", "0.20", "0.90"],
    ["Gap", "crossing a gap needs more than 140 km/h", "–", "0.80"],
    ["Photo", "photo GPS tag is far from the phone (0.5–2 km)", "0.40", "0.85"],
    ["Visit", "visit is far from the live track (0.3–1.5 km)", "0.30", "0.80"],
    ["Replay", "moving points repeat earlier days to about 1 m (15–50%)", "0.20", "0.90"],
], [0.62, 1.95, 0.4, 0.45], "g: belief in genuine when the check is passed. A single teleport gives f = 0.75.")
para("The speed check uses the fact that phones usually derive speed from the Doppler shift and not from positions, so a simple position "
     "replacement often leaves the two in disagreement. The gap check can only accuse. Silence itself is never evidence of cheating.")
heading("B. Combination", 2)
para("With two outcomes, Dempster’s rule [11] for two checks becomes")
equation(T("g=") + FRAC(SUB("g", "1") + SUB("g", "2") + T("+") + SUB("g", "1") + SUB("u", "2") + T("+") + SUB("u", "1") + SUB("g", "2"), T("1−K")), 1)
equation(T("f=") + FRAC(SUB("f", "1") + SUB("f", "2") + T("+") + SUB("f", "1") + SUB("u", "2") + T("+") + SUB("u", "1") + SUB("f", "2"), T("1−K")), 2)
para("where *K* = *g*₁*f*₂ + *f*₁*g*₂ is the conflict. The rule is applied check by check, and the order does not change the result.", indent=0)
heading("C. Coverage", 2)
para("The combined belief describes only what was observed. Let *T* be the working time, *S* the silent time, *V* the number of logged visits and "
     "*W* the number of visits during which the phone was heard within 3 min. The coverage is")
equation(T("c=min") + "<m:d><m:e>" + T("1−") + FRAC(T("S"), T("T")) + T(",  ") + FRAC(T("W"), T("V")) + "</m:e></m:d>", 3)
para("and the trust interval is", indent=0)
equation(T("[low, high]=[c g,  1−f]"), 4)
para("Only *g* is scaled: evidence that part of a day is fake remains valid when other parts are missing. This follows the idea of discounting [11], "
     "but applies it to one side. More silence therefore moves *low* down and leaves *high* unchanged, which widens the interval.", indent=0)
para("The verdict is *suspicious* if *f* ≥ 0.5, otherwise *verified* if *low* ≥ 0.6, and otherwise *unclear*. The manager sees the interval, the "
     "verdict and the result of every check in plain words.")

heading("V. Evaluation")
heading("A. Simulated Days", 2)
para("Field days with confirmed cheating are hard to obtain, so we simulate. A simulated day visits four to six clients in an area of 14 × 14 km, with changing speed "
     "and stops of 10–45 min, sampled every 15 s. GPS error drifts slowly (standard deviation 4 m), accuracy values vary, and 0.1% of the points "
     "are glitches. Half of the days have photos with a GPS tag. Signal loss removes silent periods of 12–40 min until 0, 20, 40 or 60% of the day is missing.")
para("There are three honest behaviours: normal, *glitchy* (8 m error, 1% glitches) and *no speed* (the browser does not report speed). There are seven dishonest ones. "
     "*Constant mock* sends a smooth line with fixed accuracy and zero speed. *Teleport* stays at home and jumps to each client. *Replay* sends an earlier real day. "
     "*Old photo* drives honestly but reuses one photo. *Remote visit* logs one visit 1–5 km away from the phone. *Phone off* hides 45% of the day. "
     "*Adaptive replay* knows our checks: it adds noise to a replay and sends no tagged photos.")
heading("B. Procedure", 2)
para(f"A first version, tried on development days, scaled only some checks by coverage and wrongly verified 46–100% of the *phone off* days, depending on signal loss;"
     " this led to (3) and (4). The method was then fixed and tested on 200 new days per setting with different random seeds, 8,000 days in total. "
     "The limits and beliefs in this paper were set by judgement and not optimised.")
para("We compare five alternatives. *Any warning* flags a day with any failed check or gap, as an earlier version of our application did. *Any failed check* ignores gaps. "
     f"*Average score* gives one point per passed check, none for a missing one, and averages these with the coverage; its cut-off ({R['average_cut']:.2f}) was tuned on {R['n_dev']} development days per setting. "
     "*Classifier* is a logistic regression trained on the same development days with their labels, except the two attacks that leave no trace, with the same evidence as input. *No coverage* is our method without (3). "
     "The classifier has an advantage, since a company would rarely have labelled attacks.")
heading("C. Results", 2)
names = [("any_warning", "Any warning"), ("average_score", "Average score"), ("any_failed_check", "Any failed check"),
         ("classifier", "Classifier"), ("no_discount", "No coverage"), ("interval", "Trust interval")]
table("II", "Comparison on the Test Days (%)", [["Method", "Honest accused", "Attacks found", "Phone off cleared"]] +
      [[n, f"{pct(m, HONEST):.1f}", f"{pct(m, TRACE):.1f}", f"{pct(m, ['phone_off'], 'verified'):.1f}"] for m, n in names],
      [1.12, 0.78, 0.76, 0.78], "Mean over four loss levels. Attacks found: the five attacks other than phone off and adaptive replay.")
figure(os.path.join(RES, "fig_accused.png"), "Fig. 2.  Honest days marked as suspicious (mean of three honest behaviours, 600 simulated days per point).",
       "Line chart of honest days accused against signal loss: any warning rises to about 100 percent, the trust interval stays at 0.")
para(f"*Honest workers.* Table II and Fig. 2 show the main result. The trust interval accused none of the 2,400 honest days (95% Wilson interval 0–0.16%). *Any warning* accused "
     f"nearly every honest day once signal was lost. *Average score* accused {pct('average_score', HONEST):.1f}%, mostly days on which the browser gave no speed, because it counts missing evidence as failure.")
para(f"*Attacks.* Our method found {pct('interval', TRACE):.1f}% of the five attacks that leave a trace. *Any failed check* and the classifier found more ({pct('classifier', TRACE):.1f}%), "
     f"so the interval is not the best detector. The difference is in the attacks that are missed: both alternatives then cleared the day ({pct('classifier', TRACE, 'verified'):.1f}% of these attack days), while our method "
     "never verified one and answered *unclear*.")
para(f"*Silence.* A worker who switches the phone off leaves no contradiction. The classifier cleared {pct('classifier', ['phone_off'], 'verified'):.1f}% of these days and *no coverage* cleared {pct('no_discount', ['phone_off'], 'verified'):.1f}%. "
     "With coverage, all of them were *unclear*. This comparison isolates the effect of (3).")
figure(os.path.join(RES, "fig_verdicts.png"), "Fig. 3.  Verdicts of the trust interval for each behaviour (800 simulated days per bar).",
       "Stacked bars of suspicious, unclear and verified shares for ten behaviours.")
u = [pct("interval", HONEST, "unclear", [q]) for q in Q]
para(f"*The price.* Honest days also become *unclear* when evidence is missing: {u[0]:.0f}% without loss, {u[1]:.0f}% at 20% loss, and {u[2]:.0f}% at 40% and 60% loss (Fig. 3 shows the mean). "
     "The method does not remove the need to look at such days. It says that the evidence cannot settle them.")
a = R["rates"]["interval"]["adaptive_replay"]
para(f"*Undetected attack.* Without signal loss, *adaptive replay* was verified on {100 * a['0.0']['verified']:.0f}% of the days. No check in Table I can see it, which motivates Section VI. A *verified* verdict therefore means that no contradiction was found in "
     "well-covered evidence. It is not proof.")
w = lambda c, k: pct("without_" + c, [k])   # noqa: E731
para(f"*Ablation.* Removing one check at a time shows which attack each one covers. Without the speed check, detection of *constant mock* falls from 100% to {w('speed', 'constant_mock'):.0f}%; without replay, *replay* falls "
     f"to {w('replay', 'replay'):.0f}%; without teleport, *teleport* falls to {w('teleport', 'teleport'):.0f}%; without photo, *old photo* falls from {pct('interval', ['old_photo']):.0f}% to {w('photos', 'old_photo'):.0f}%; and without visit, *remote visit* falls from "
     f"{pct('interval', ['remote_visit']):.0f}% to {w('visits', 'remote_visit'):.0f}%. The signal and gap checks did not improve detection of any simulated attack, so their value is not shown here.")
para("*Cost.* Judging one day of about 1,000 points took about 4 ms on the development computer, in plain Python.")

heading("VI. Motion Evidence")
heading("A. Check", 2)
para("A replayed route moves on the map while the real phone does something else. Between two GPS points the web page therefore computes three numbers: the standard deviation of the acceleration, "
     "called *shake*, and the rotation around the direction of gravity, called *turn*, in the two axis orders that browsers use. Because the turn is measured around gravity, the phone may lie in any position. "
     "Raw sensor data never leaves the phone.")
para("The server joins points into blocks of at least 15 s and 60 m and looks only at blocks faster than 3 m/s. The first test is the share of these blocks in which the phone lay still (shake below 0.12 m/s²); *f* rises to 0.9 between 30% and 70%. "
     "The second test needs at least 12 corners above 30° and correlates the change of GPS direction with the turn. *f* rises to 0.85 as the absolute correlation falls from 0.25 to 0.15. The larger *f* counts. "
     "Passing gives *g* = 0.45, or 0.25 with too few corners. If the sensor is missing or refused, the check is left out like any other.")
heading("B. Results", 2)
para("We used new simulated days on winding city roads, again with separate development and test seeds and 200 test days per setting. Development led to three changes: a higher weight for the second test, lower correlation limits, and the removal of GPS glitches and U-turns, "
     "after a glitch had caused one false accusation. Honest phones were kept still, handled often, or carried in a smooth car, and simulated browsers differed in axis order and sign. Every replay adds noise, as *adaptive replay* does.")
mo = lambda m, k, x="suspicious", qs=Q: f"{100 * sum(MO[m][k][q][x] for q in qs) / len(qs):.0f}"   # noqa: E731
table("III", "Effect of the Motion Check (%)", [["Behaviour", "Suspicious before", "Suspicious after", "Verified after, no loss"]] +
      [[n, mo("seven_checks", k), mo("with_motion", k), mo("with_motion", k, "verified", ["0.0"])] for k, n in [
          ("honest", "Honest"), ("honest_handled", "Honest, phone handled"), ("honest_smooth", "Honest, smooth car"), ("honest_no_sensor", "Honest, no sensor"),
          ("replay_table", "Replay, phone on table"), ("replay_other_trip", "Replay on another trip"), ("replay_no_sensor", "Replay, sensor refused"), ("replay_forged", "Replay, motion forged")]],
      [1.42, 0.68, 0.68, 0.72], "First two columns: mean over four loss levels. The rows share the same simulated GPS days within each group.")
para(f"Table III shows the effect. A replay with the phone on a table was always found. A replay during another trip was found on {mo('with_motion', 'replay_other_trip', qs=['0.0'])}% of the days without signal loss but only {mo('with_motion', 'replay_other_trip', qs=['0.6'])}% at 60% loss, "
     f"when few corners remain. No honest day was accused. Motion also helped honest workers: at 20% loss, verified days rose from {mo('seven_checks', 'honest', 'verified', ['0.2'])}% to {mo('with_motion', 'honest', 'verified', ['0.2'])}%.")
para(f"Two attacks remain. A worker who refuses the sensor is judged by the first seven checks alone, and one who also replays the recorded motion passes; at 20% loss forged motion even raised verified days from {mo('seven_checks', 'replay_forged', 'verified', ['0.2'])}% to {mo('with_motion', 'replay_forged', 'verified', ['0.2'])}%. "
     "Software in a web page cannot prevent this, because the worker controls the browser. The check raises the effort for cheating from installing an app to writing code.")

heading("VII. Implementation")
para("The method is part of a web application built with Flask, SQLite and Leaflet. The manager’s dashboard refreshes every 10 s and shows each vehicle’s interval, "
     "automatic arrival and departure times at client locations, and the day’s events. The monthly report splits the distance into verified, unclear and suspicious kilometres, so "
     "unclear distance can be discussed instead of refused. An earlier version of the application, before the trust interval was added, was used once on a real phone and recorded five points with an accuracy of about 11 m. "
     "This showed that collection works, but says nothing about detection accuracy. The motion code was tested only with artificial sensor events in a desktop browser, not yet on a phone.")

heading("VIII. Limitations and Ethics")
para("All detection results come from simulation, and the same author designed the simulator and the checks. Real phones may behave differently: some hold their position while standing still, and some fake-GPS apps imitate changing accuracy and speed. The motion model is also simplified: real roads, vehicles and pockets will give weaker agreement. "
     "The percentages should be read as a comparison of methods under equal conditions and not as expected field performance. The belief values were chosen by hand. Dempster’s rule assumes independent evidence, which is only approximately true here, since several checks use the same track. "
     "A field study with volunteers who follow scripted honest and dishonest days is the necessary next step.")
para("Tracking staff is intrusive. Workers should be told what is recorded, tracking should run only between the start and end of the day, and a *suspicious* verdict should start a conversation and never lead to an automatic penalty. "
     "Showing the reason for each verdict gives the worker something concrete to answer.")

heading("IX. Conclusion")
para("Field evidence is often incomplete, and incomplete is not the same as dishonest. By letting contradiction lower a trust interval and silence widen it, the proposed method avoided accusing honest workers in simulation and did not clear days that it "
     "had not observed. Motion evidence closes one important hole and leaves two that software alone cannot close. The method gives up some decisiveness for this. Whether the balance holds outside simulation has to be shown with real field data.")

heading("Acknowledgment")
para("[Edit before submission.] An AI assistant (Claude, Anthropic) was used to write the software, the simulation and a draft of all sections of this paper. The author reviewed the content and is responsible for it.")

heading("References")
for i, t in enumerate([
    "W. He, X. Liu, and M. Ren, “Location cheating: A security challenge to location-based social network services,” in *Proc. 31st Int. Conf. Distrib. Comput. Syst. (ICDCS)*, 2011, pp. 740–749, doi: 10.1109/ICDCS.2011.42.",
    "K. Pelechrinis, P. Krishnamurthy, and K. Zhang, “Gaming the game: Honeypot venues against cheaters in location-based social networks,” 2012, *arXiv:1210.4517*.",
    "M. Elhamshary, A. Basalamah, and M. Youssef, “A fine-grained indoor location-based social network,” *IEEE Trans. Mobile Comput.*, vol. 16, no. 5, pp. 1203–1217, May 2017, doi: 10.1109/TMC.2016.2591532.",
    "S. Saroiu and A. Wolman, “Enabling new mobile applications with location proofs,” in *Proc. 10th Workshop Mobile Comput. Syst. Appl. (HotMobile)*, 2009, pp. 1–6, doi: 10.1145/1514411.1514414.",
    "R. Hasan and R. Burns, “Where have you been? Secure location provenance for mobile devices,” 2011, *arXiv:1107.1821*.",
    "R. De Viti, P. Ingo, I. Sheff, P. Druschel, and D. Garg, “ProLoc: Robust location proofs in hindsight,” 2024, *arXiv:2404.04297*.",
    "P. Jiang, H. Wu, and C. Xin, “DeepPOSE: Detecting GPS spoofing attack via deep recurrent neural network,” *Digit. Commun. Netw.*, vol. 8, no. 5, pp. 791–803, Oct. 2022, doi: 10.1016/j.dcan.2021.09.006.",
    "S. Narain, A. Ranganathan, and G. Noubir, “Security of GPS/INS based on-road location tracking systems,” in *Proc. IEEE Symp. Secur. Privacy (SP)*, 2019, pp. 587–601, doi: 10.1109/SP.2019.00068.",
    "W. Liu and P. Papadimitratos, “Coordinated position falsification attacks and countermeasures for location-based services,” 2025, *arXiv:2510.27346*.",
    "A. Sharma, M. Yang, M. Farhadloo, S. Ghosh, B. Jayaprakash, and S. Shekhar, “Towards physics-informed diffusion for anomaly detection in trajectories,” 2025, *arXiv:2506.06999*.",
    "G. Shafer, *A Mathematical Theory of Evidence*. Princeton, NJ, USA: Princeton Univ. Press, 1976.",
    "H. Tao, H. Li, and M. Lu, “A method of detections’ fusion for GNSS anti-spoofing,” *Sensors*, vol. 16, no. 12, Art. no. 2187, Dec. 2016, doi: 10.3390/s16122187.",
    "K. Qin, Y. Wang, and B. Wang, “Detecting anomalous trajectories using the Dempster-Shafer evidence theory considering trajectory features from taxi GNSS data,” *Information*, vol. 9, no. 10, Art. no. 258, Oct. 2018, doi: 10.3390/info9100258.",
], 1):
    p = para(f"[{i}]\t{t}", 8, AL.LEFT, indent=-0.25)
    p.paragraph_format.left_indent = Inches(0.25)
    p.paragraph_format.tab_stops.add_tab_stop(Inches(0.25))

doc.core_properties.title = "Missing Is Not Fake: Trust Intervals for Verifying Field Visits"
doc.core_properties.author = ""
doc.save(os.path.join(HERE, "trust_interval_paper.docx"))
