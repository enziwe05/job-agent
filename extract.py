
from pydantic import BaseModel
from anthropic import Anthropic
from dotenv import load_dotenv
from fastapi import FastAPI
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.units import mm
from fastapi.responses import FileResponse
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.lib import colors
from reportlab.platypus import HRFlowable
import re
import os
import uuid
import json
import hashlib
import httpx
from html.parser import HTMLParser
load_dotenv()

client = Anthropic()
app = FastAPI()

from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

APPLICATIONS_FILE = "applications.json"

def load_applications():
    if os.path.exists(APPLICATIONS_FILE):
        with open(APPLICATIONS_FILE, "r") as f:
            return json.load(f)
    return {}

applications = load_applications()

def save_applications():
    with open(APPLICATIONS_FILE, "w") as f:
        json.dump(applications, f, indent=2)

def job_fingerprint(job_description: str) -> str:
    # Normalize so slightly different copies of the same posting collide:
    # drop tracking URLs, collapse whitespace, lowercase, then hash.
    text = re.sub(r"https?://\S+", "", job_description or "")
    text = re.sub(r"\s+", " ", text).strip().lower()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def find_duplicate(fingerprint: str):
    # Return the id of an already-processed job with the same fingerprint, else None.
    for existing_id, existing in applications.items():
        if existing.get("fingerprint") == fingerprint:
            return existing_id
    return None

def backfill_fingerprints():
    # Give jobs already stored (before fingerprinting existed) a fingerprint,
    # so we don't re-run the pipeline / re-email about them.
    changed = False
    for app_data in applications.values():
        if "fingerprint" not in app_data and app_data.get("raw_job"):
            app_data["fingerprint"] = job_fingerprint(app_data["raw_job"])
            changed = True
    if changed:
        save_applications()

backfill_fingerprints()


class _TextExtractor(HTMLParser):
    # Pull the visible text out of an HTML page, skipping script/style/head.
    def __init__(self):
        super().__init__()
        self._skip = 0
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "head"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "head") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self._skip == 0:
            t = data.strip()
            if t:
                self.chunks.append(t)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception:
        pass
    text = "\n".join(parser.chunks)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


JOB_FETCH_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def fetch_job_text(url: str) -> str:
    # Follow the digest's tracking link to the real job page and return its
    # visible text. Returns "" on any failure so the caller can skip cleanly.
    try:
        with httpx.Client(follow_redirects=True, timeout=20.0, headers=JOB_FETCH_HEADERS) as c:
            resp = c.get(url)
            resp.raise_for_status()
            return html_to_text(resp.text)
    except Exception as e:
        print(f"[fetch_job_text] failed for {url}: {e}")
        return ""


class ApplyRequest(BaseModel):
    job_description: str | None = None
    job_url: str | None = None


def run_pipline(job_description: str):
 
    class ParsejobIntake(BaseModel):
        company : str
        job_title : str
        required_skills : list[str]
        responsibilities : list[str]
        seniority : str

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens = 1000,
        messages = [{"role":"user", "content":f"Extract the company name, job title, skills, responsibility and seniority of the job post and give me back JSON, no explanation no markdown fences in this format: {{\"company\":\"company\", \"job_title\":\"job title\", \"required_skills\":[\"skill1\", \"skill2\"],\"responsibilities\":[\"responsibility 1\", \"responsibility 2\"],\"seniority\":\"seniority\"}} heres the job post {job_description}" }, 
                    {"role":"assistant", "content":"{"}]
    )

    result = "{" +  response.content[0].text
    parsed_result = json.loads(result)
    validated_result = ParsejobIntake(**parsed_result)
    

    def read_cv():
        with open("master_cv.txt", "r") as f:
            return f.read()

    class MatchAnalyisis(BaseModel):
        matching_skills: list[str]
        gaps: list[str]
        angle: str

    cv_text = read_cv()

    skills_line = ", ".join(validated_result.required_skills)
    resp_line = ", ".join(validated_result.responsibilities)

    second_response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=1000,
        messages=[{"role": "user", "content": f"""Compare this job against this CV.

    JOB TITLE: {validated_result.job_title}
    REQUIRED SKILLS: {skills_line}
    RESPONSIBILITIES: {resp_line}

    CV:
    {cv_text}

    Return matching_skills (skills the CV clearly evidences), gaps (required skills the CV does not evidence), and angle (one sentence on the strongest pitch for this application).
    For EACH required skill and EACH responsibility, decide whether the CV
    evidences it. Evidenced items go in matching_skills. Unevidenced items
    go in gaps. Every item must appear in exactly one of the two lists.
    Judge against the whole CV including projects and client work, not just
    the skills section.
    For each item, cite the specific CV line that evidences it. If you
    cannot point to a concrete line, it goes in gaps.
    Anything not clearly evidenced in the CV goes in gaps. Do not stretch adjacent experience into a match.

    JSON only, no markdown fences, this shape:
    {{"matching_skills": ["skill 1", "skill 2"], "gaps": ["gap 1", "gap 2"], "angle": "one sentence"}}"""}]
    )
    cv_response = second_response.content[0].text.strip().removeprefix("```json").removesuffix("```").strip()
    start = cv_response.find("{")
    end = cv_response.rfind("}") + 1
    json_only = cv_response[start:end]
    parsed_cv = json.loads(json_only)
    validated_cv = MatchAnalyisis(**parsed_cv)
    

    third_response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2000,
        messages=[{"role": "user", "content": f"""create the tailored cv
        JOB TITLE: {validated_result.job_title}
        COMPANY : {validated_result.company}

        what the job wants : {skills_line}

        cv: {cv_text}

        what matches : { validated_cv.matching_skills}
        
        the pitch to lead with: {validated_cv.angle}

        gaps: {validated_cv.gaps}

        Reorder and reword. Invent nothing. Every claim must trace to the master CV.
        Lead with the projects most relevant to this job.
        Don't pass gaps at all. Instead: Every claim must be traceable to a specific line in the master CV. If you cannot point to the line, omit the claim.
        Return plain text, ready to read. No JSON, no commentary.
        cut anything irrelevant to this job, and rewrite what survives in the job's language.
        keep the m26 project 
        remove any bracketed placeholder text rather than reproduce it 
        """}]
        )

    tailored_cv = third_response.content[0].text


    forth_response = client.messages.create(
        model = "claude-haiku-4-5-20251001",
        max_tokens = 1000,
        messages = [{"role":"user", "content" : f""" Create a cover letter using the following

        JOB title : {validated_result.job_title}
        COMPANY: {validated_result.company}

        CV: {tailored_cv}

        pitch to lead with {validated_cv.angle}

        these are gaps areas i dont have experience in dont refrence them gaps: {validated_cv.gaps}

        write sentences that are true on its own dont merge 2 true facts into one that could possibly impy a 3rd thing 
        Invent nothing. Every claim must trace to the master CV.
        Do not make verdict-style claims about how well you match the role overall,
        e.g. "I have already solved the core problems this role requires" or
        "I am the ideal candidate." Every sentence must describe a specific thing
        built or did — not an evaluation of your own fit.
        Lead with the projects most relevant to this job.
        Return plain text, ready to read. No JSON, no commentary.
        say whats done for bracketed placeholder text 
    
        """}]
    )
    cover_letter = forth_response.content[0].text

    matched = len(validated_cv.matching_skills)
    total = matched + len(validated_cv.gaps)
    match_score = round((matched / total) * 100) if total > 0 else 0

    return {
        "job_title": validated_result.job_title,
        "company": validated_result.company,
        "gaps": validated_cv.gaps,
        "matching_skills": validated_cv.matching_skills,
        "match_score": match_score,
        "tailored_cv": tailored_cv,
        "cover_letter": cover_letter
    }


if __name__ =="__main__":
    result = run_pipline("some short fake job description for testing, e.g. Junior AI Engineer at TestCo, Python and REST API experience required")
    print(result)



def make_pdf(text: str, filename: str):
    os.makedirs("output", exist_ok=True)
    path = os.path.join("output", filename)

    doc = SimpleDocTemplate(
        path, pagesize=A4,
        leftMargin=18*mm, rightMargin=18*mm,
        topMargin=16*mm, bottomMargin=16*mm
    )

    name_style = ParagraphStyle("name", fontName="Helvetica-Bold", fontSize=20,
                                alignment=TA_CENTER, spaceAfter=2, leading=24)
    contact_style = ParagraphStyle("contact", fontName="Helvetica", fontSize=9,
                                   alignment=TA_CENTER, textColor=colors.HexColor("#444444"), leading=13)
    section_style = ParagraphStyle("section", fontName="Helvetica-Bold", fontSize=11,
                                   textColor=colors.HexColor("#1F3864"), spaceBefore=10,
                                   spaceAfter=3, leading=14)
    sub_style = ParagraphStyle("sub", fontName="Helvetica-Bold", fontSize=10,
                               spaceBefore=6, spaceAfter=1, leading=13)
    body_style = ParagraphStyle("body", fontName="Helvetica", fontSize=9.5,
                                leading=13, spaceAfter=2)
    bullet_style = ParagraphStyle("bullet", parent=body_style, leftIndent=10,
                                  bulletIndent=2, spaceAfter=2)

    def esc(s):
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    story = []
    lines = [l.rstrip() for l in text.split("\n")]
    first_real = next((i for i, l in enumerate(lines) if l.strip()), 0)
    header_done = False

    for i, raw in enumerate(lines):
        line = raw.strip()

        if not line or set(line) <= {"-", "=", "_"}:
            continue

        clean = esc(line.lstrip("#").strip().strip("*"))

        if i == first_real:
            story.append(Paragraph(clean.upper(), name_style))
            continue

        if not header_done and ("@" in line or "github" in line.lower() or "linkedin" in line.lower() or "|" in line):
            story.append(Paragraph(clean, contact_style))
            continue

        is_heading = (
            line.startswith("#")
            or (line.isupper() and len(line) < 45)
        )

        if is_heading:
            if not header_done:
                story.append(Spacer(1, 4))
                story.append(HRFlowable(width="100%", thickness=0.8,
                                        color=colors.HexColor("#999999")))
                header_done = True
            story.append(Paragraph(clean.upper(), section_style))
            continue

        header_done = True

        if line.startswith("- ") or line.startswith("• ") or line.startswith("* "):
            story.append(Paragraph(esc(line[2:].strip()), bullet_style, bulletText="•"))
            continue

        if raw.startswith("**") and raw.rstrip().endswith("**"):
            story.append(Paragraph(f"<b>{clean}</b>", sub_style))
            continue

        story.append(Paragraph(clean, body_style))

    doc.build(story)
    return path

@app.post("/apply")
def apply(request : ApplyRequest):
    job_description = (request.job_description or "").strip()
    source_url = (request.job_url or "").strip()

    # Digest jobs arrive as a link only. Follow it and scrape the description.
    if len(job_description) < 300 and source_url:
        job_description = fetch_job_text(source_url)

    # Still nothing usable (fetch failed, or the link wasn't a real job page).
    # Report duplicate=True so the workflow's If node suppresses the email.
    if len(job_description) < 300:
        return {
            "duplicate": True,
            "skipped": True,
            "reason": "no usable job description",
            "result": None
        }

    fingerprint = job_fingerprint(job_description)

    # Already processed this job? Skip the expensive Claude pipeline and
    # tell the caller it's a duplicate so it can suppress the notification.
    existing_id = find_duplicate(fingerprint)
    if existing_id is not None:
        return {
            "id": existing_id,
            "duplicate": True,
            "result": applications[existing_id]
        }

    result = run_pipline(job_description)
    result["raw_job"] = job_description
    result["source_url"] = source_url
    result["fingerprint"] = fingerprint
    new_id = str(uuid.uuid4())
    applications[new_id] = result
    save_applications()
    return {
         "id" : new_id,
         "duplicate": False,
         "result" : result
    }

class ApproveRequest(BaseModel):
     id:str
     approved:bool

@app.post("/approve")
def approve(request: ApproveRequest):
    if request.id not in applications:
        return {"status": "id not found"}

    app_data = applications[request.id]

    if not request.approved:
        app_data["status"] = "rejected"
        save_applications()
        return {"status": "rejected"}

    company = app_data.get("company", "company").replace(" ", "_").replace("/", "-")
    title = app_data.get("job_title", "role").replace(" ", "_").replace("/", "-")
    short_id = request.id[:8]

    cv_file = make_pdf(app_data["tailored_cv"], f"CV_{company}_{title}_{short_id}.pdf")
    letter_file = make_pdf(app_data["cover_letter"], f"CoverLetter_{company}_{title}_{short_id}.pdf")

    urls = re.findall(r"https://[^\s]+", app_data.get("raw_job", ""))
    apply_url = next((u for u in urls if "clk" in u or "pagead" in u), urls[0] if urls else None)

    app_data["status"] = "approved"
    app_data["cv_pdf"] = cv_file
    app_data["cover_letter_pdf"] = letter_file
    app_data["apply_url"] = apply_url
    save_applications()

    return {
        "status": "approved",
        "cv_pdf": cv_file,
        "cover_letter_pdf": letter_file,
        "apply_url": apply_url
    }

@app.get("/applications")
def get_applications():
    return applications

@app.get("/")
def home():
    return FileResponse("index.html")