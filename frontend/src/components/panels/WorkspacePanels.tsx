import { ChatNotice } from "../chat/ChatNotice";
import type { ChatNoticeItem } from "../chat/chatHelpers";
import type { WorkspaceService } from "../shell/types";
import type { PanelModel } from "./useWorkspacePanels";
import { EditorPanel } from "./EditorPanel";
import { ContactsPanel } from "./ContactsPanel";
import { ClassroomPanel } from "./ClassroomPanel";
import { SpacePanel } from "./SpacePanel";
import { TasksPanel } from "./TasksPanel";
import "./workspacePanels.css";

export function WorkspacePanels({
  model,
  service,
  onAsk,
  notice,
}: {
  model: PanelModel;
  service: WorkspaceService;
  onAsk: (prompt: string) => void;
  notice?: ChatNoticeItem;
}) {
  const { genericPanel, peopleCreateOpen, clError, tasksBoardError, chatSpaceError } = model;
  const error =
    service === "classroom"
      ? clError
      : service === "tasks"
        ? tasksBoardError
        : service === "chat"
          ? chatSpaceError || genericPanel.error
          : genericPanel.error;
  return (
    <section key={service} className="service-subpanel panel-b">
      {notice && <ChatNotice notice={notice} />}
      {error && !peopleCreateOpen && (
        <ChatNotice notice={{ id: "panel-error", variant: "error", detail: error }} />
      )}
      {service === "classroom" ? (
        <ClassroomPanel model={model} />
      ) : service === "tasks" ? (
        <TasksPanel model={model} />
      ) : service === "people" ? (
        <ContactsPanel model={model} />
      ) : service === "chat" ? (
        <SpacePanel model={model} />
      ) : (
        <EditorPanel model={model} onAsk={onAsk} />
      )}
    </section>
  );
}
