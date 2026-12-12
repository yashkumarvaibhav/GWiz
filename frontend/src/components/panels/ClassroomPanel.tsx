import { ArrowLeft, BookOpen, ClipboardList, GraduationCap, Paperclip } from "lucide-react";
import { genericPanelString as field, type PanelModel } from "./useWorkspacePanels";
import { Avatar, LinkOut } from "./PanelTools";
import type { GenericPanelRow } from "../../types";

type ClassroomAttachment = {
  kind: "drive" | "form" | "youtube" | "link";
  title: string;
  link?: string | null;
  thumbnail?: string | null;
};

type ClassroomStreamPost = {
  id?: string;
  text?: string | null;
  state?: string | null;
  creation_time?: string | null;
  update_time?: string | null;
  alternate_link?: string | null;
  creator_user_id?: string | null;
  attachments?: ClassroomAttachment[] | null;
};

type ClassroomPerson = {
  user_id?: string | null;
  name?: string | null;
  email?: string | null;
  photo_url?: string | null;
};

type ClassroomMaterial = {
  id?: string;
  title?: string | null;
  description?: string | null;
  state?: string | null;
  creation_time?: string | null;
  alternate_link?: string | null;
  attachments?: ClassroomAttachment[] | null;
};

type ClassroomSubmissionSummary = {
  id?: string;
  state?: string | null;
  late?: boolean;
  assigned_grade?: number | null;
  draft_grade?: number | null;
  alternate_link?: string | null;
  update_time?: string | null;
};

type ClassroomCourseworkItem = {
  id?: string;
  title?: string | null;
  description?: string | null;
  work_type?: string | null;
  state?: string | null;
  max_points?: number | null;
  due?: string | null;
  alternate_link?: string | null;
  submission?: ClassroomSubmissionSummary | null;
  attachments?: ClassroomAttachment[] | null;
};

type ClassroomGradeSummary = {
  earned?: number | null;
  max?: number | null;
};

function formatClassroomTimestamp(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString([], { month: "short", day: "numeric", year: "numeric" });
}


function Attachments({ items }: { items?: ClassroomAttachment[] | null }) {
  return items?.length ? (
    <div className="pb-attachments">
      {items.map((a, i) =>
        a.link && /^https?:\/\//i.test(a.link) ? (
          <a href={a.link} target="_blank" rel="noreferrer" key={i}>
            <Paperclip size={14} />
            {a.title}
          </a>
        ) : (
          <span key={i}>{a.title}</span>
        ),
      )}
    </div>
  ) : null;
}
function Status({ work }: { work: ClassroomCourseworkItem }) {
  const s = work.submission;
  if (s?.assigned_grade != null)
    return (
      <span className="pb-chip">
        {s.assigned_grade}
        {work.max_points != null && " / " + work.max_points}
      </span>
    );
  if (s?.state === "TURNED_IN" || s?.state === "RETURNED")
    return (
      <span className="pb-chip ok">
        {s.state === "RETURNED" ? "Returned" : "Turned in"}
        {s.late && " · Late"}
      </span>
    );
  if (!work.due) return <small>No due date</small>;
  const due = new Date(work.due);
  if (due.getTime() < Date.now()) return <span className="pb-chip missing">Missing</span>;
  return (
    <span title={due.toLocaleString()} className="pb-chip due">
      Due{" "}
      {due.toLocaleDateString(
        undefined,
        due.getTime() - Date.now() < 604800000 ? { weekday: "short" } : { month: "short", day: "numeric" },
      )}
    </span>
  );
}

export function ClassroomPanel({ model: m }: { model: PanelModel }) {
  const { clActiveCourse: c, clTab: tab, clCourses: courses } = m;
  const courseCard = (row: GenericPanelRow) => (
    <article className="pb-card" key={row.id}>
      <button className="pb-main" onClick={() => m.openClassroomCourse(row)}>
        <span className="pb-icon">
          <GraduationCap size={20} />
        </span>
        <span>
          <strong>{field(row, "name")}</strong>
          <small>
            {[field(row, "section"), field(row, "owner_name"), field(row, "room")].filter(Boolean).join(" · ")}
          </small>
        </span>
      </button>
      <div className="pb-actions">
        <button
          aria-label="Open classwork"
          onClick={() => {
            void m.openClassroomCourse(row);
            m.setClTab("classwork");
          }}
        >
          <ClipboardList size={16} />
          Classwork
        </button>
        <LinkOut href={field(row, "alternate_link")} label="Open in Classroom" />
      </div>
    </article>
  );
  if (!c) {
    const archived = courses.filter((row) => row.state === "ARCHIVED");
    return (
      <div className="pb-scroll pb-courses">
        <h2>All classes</h2>
        {m.clCoursesLoading ? (
          <p>Loading classes…</p>
        ) : courses.length ? (
          courses.filter((row) => row.state !== "ARCHIVED").map(courseCard)
        ) : (
          <p>No classes yet</p>
        )}
        {archived.length > 0 && (
          <button aria-expanded={m.clShowArchived} onClick={() => m.setClShowArchived(!m.clShowArchived)}>
            Archived classes ({archived.length})
          </button>
        )}
        {m.clShowArchived && archived.map(courseCard)}
      </div>
    );
  }
  const teachers = (c.teachers || []) as ClassroomPerson[];
  const students = (c.students || []) as ClassroomPerson[];
  const posts = (c.stream || []) as ClassroomStreamPost[];
  const works = (c.coursework || []) as ClassroomCourseworkItem[];
  const materials = (c.materials || []) as ClassroomMaterial[];
  const grade = c.grade_summary as ClassroomGradeSummary | undefined;
  const upcoming = works
    .filter((w) => w.due && Date.parse(w.due) > Date.now())
    .sort((a, b) => Date.parse(a.due!) - Date.parse(b.due!))
    .slice(0, 4);
  const first = works.find((w) => w.due && Date.parse(w.due) >= Date.now() && w.submission?.state !== "TURNED_IN");
  return (
    <div className="pb-scroll" key={c.id}>
      <div className="pb-tools">
        <button onClick={m.closeClassroomCourse}>
          <ArrowLeft size={16} />
          All classes
        </button>
        <span className="pb-grow" />
        <LinkOut label="Open in Classroom" href={field(c, "alternate_link")} />
      </div>
      <div className="pb-banner">
        <GraduationCap size={160} />
        <h2>{field(c, "name")}</h2>
        {[field(c, "section"), field(c, "owner_name") || teachers[0]?.name, field(c, "room")]
          .filter(Boolean)
          .join(" · ")}
      </div>
      <div className="pb-tabs pb-course-tabs" role="tablist">
        {(["stream", "classwork", "people", "grades"] as const).map((name) => (
          <button key={name} role="tab" aria-selected={tab === name} onClick={() => m.setClTab(name)}>
            {name[0].toUpperCase() + name.slice(1)}
          </button>
        ))}
      </div>
      <div className="pb-work">
        {m.clDetailLoading ? (
          <p>Loading course…</p>
        ) : tab === "stream" ? (
          <>
            {field(c, "description") && <div>{field(c, "description")}</div>}
            {upcoming.length > 0 && (
              <>
                <strong>Upcoming</strong>
                {upcoming.map((w) => (
                  <button
                    key={w.id}
                    onClick={() => {
                      m.setClTab("classwork");
                      m.setClExpandedWorkId(w.id!);
                    }}
                  >
                    {w.title} · {formatClassroomTimestamp(w.due)}
                  </button>
                ))}
              </>
            )}
            {!posts.length && <p>No announcements yet</p>}
            {posts.map((post) => (
              <article key={post.id} className="pb-card">
                <div className="pb-line">
                  <strong className="pb-grow">
                    {teachers.find((t) => t.user_id === post.creator_user_id)?.name || "Announcement"}
                  </strong>
                  <small>{formatClassroomTimestamp(post.creation_time)}</small>
                  <LinkOut label="Open announcement in Classroom" href={post.alternate_link} />
                </div>
                {post.text}
                <Attachments items={post.attachments} />
              </article>
            ))}
          </>
        ) : tab === "people" ? (
          [teachers, students].map((list, i) => (
            <div key={i}>
              <strong>
                {i ? "Classmates" : "Teachers"} ({list.length})
              </strong>
              {i === 1 && list.length <= 1 ? (
                <p>Google may limit which classmates you can see for this course.</p>
              ) : (
                !list.length && <p>No entries available</p>
              )}
              {list.map((person) => (
                <div className="pb-line" key={person.user_id}>
                  <Avatar name={person.name || "?"} photo={person.photo_url} />
                  <div>
                    {person.name}
                    <small>{person.email}</small>
                  </div>
                </div>
              ))}
            </div>
          ))
        ) : (
          <>
            {tab === "grades" && (
              <strong>
                {grade?.max ? "Total · " + grade.earned + " / " + grade.max : "No grade total available"}
              </strong>
            )}
            {!works.length && <p>No assignments yet</p>}
            {works.map((w) => {
              const expanded = m.clExpandedWorkId === null ? w === first : m.clExpandedWorkId === w.id;
              return (
                <article key={w.id} className="pb-card" data-expanded={expanded}>
                  <button
                    className="pb-main"
                    aria-expanded={expanded}
                    onClick={() => m.setClExpandedWorkId(expanded ? "" : w.id!)}
                  >
                    <span className="pb-icon">
                      <ClipboardList size={18} />
                    </span>
                    <span className="pb-grow">{w.title}</span>
                    <Status work={w} />
                  </button>
                  {expanded && (
                    <div className="pb-work-body">
                      {w.description}
                      <Attachments items={w.attachments} />
                      <small>
                        {w.due && "Due " + formatClassroomTimestamp(w.due)}{" "}
                        {w.max_points != null && w.max_points + " points"}
                      </small>
                      <LinkOut href={w.alternate_link} label="Open in Classroom">
                        Open in Classroom
                      </LinkOut>
                    </div>
                  )}
                </article>
              );
            })}
            {tab === "classwork" &&
              materials.map((mat) => (
                <article className="pb-card" key={mat.id}>
                  <div className="pb-line">
                    <span className="pb-icon">
                      <BookOpen size={18} />
                    </span>
                    <span className="pb-grow">{mat.title}</span>
                    <small>Material</small>
                    <LinkOut label="Open in Classroom" href={mat.alternate_link} />
                  </div>
                  {mat.description}
                  <Attachments items={mat.attachments} />
                </article>
              ))}
          </>
        )}
      </div>
    </div>
  );
}
