import { CalendarDays, CheckCircle2, FileText, Mail, ShieldCheck } from "lucide-react";

export function ProductPreview() {
  return (
    <div className="lp-preview" aria-hidden="true">
      <div className="lp-preview-topbar">
        <span />
        <span />
        <span />
        <strong>GWiz</strong>
      </div>
      <div className="lp-preview-body">
        <aside className="lp-preview-rail" aria-label="Workspace services">
          <div className="lp-preview-rail-item active">
            <Mail size={16} aria-hidden="true" />
            <span>Gmail</span>
          </div>
          <div className="lp-preview-rail-item">
            <CalendarDays size={16} aria-hidden="true" />
            <span>Calendar</span>
          </div>
          <div className="lp-preview-rail-item">
            <FileText size={16} aria-hidden="true" />
            <span>Drive</span>
          </div>
        </aside>
        <section className="lp-preview-chat" aria-label="Sample assistant conversation">
          <div className="lp-preview-message assistant">
            <span>GWiz</span>
            <p>I found the unread internship thread and the related calendar block.</p>
          </div>
          <div className="lp-preview-message user">
            <p>Draft a reply and schedule follow-up time.</p>
          </div>
          <div className="lp-preview-review">
            <div>
              <ShieldCheck size={18} aria-hidden="true" />
              <strong>Review required</strong>
            </div>
            <p>Email draft and calendar hold are staged. Nothing runs until approved.</p>
            <button type="button" tabIndex={-1}>
              <CheckCircle2 size={16} aria-hidden="true" />
              Approve
            </button>
          </div>
          <div className="lp-preview-composer">
            <span>Ask GWiz about your workspace...</span>
            <button type="button" tabIndex={-1}>Send</button>
          </div>
        </section>
      </div>
    </div>
  );
}
