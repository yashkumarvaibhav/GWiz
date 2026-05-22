from __future__ import annotations

from uuid import uuid4
from typing import Any
from datetime import datetime

from backend.utils.api_wrapper import WorkspaceCLIWrapper
from backend.services.email_parser import parse_email
from backend.core.explanation_generator import explain_intent, explain_suggestion
from backend.langchain.langchain_agent import LangChainWorkspaceAgent
from backend.langchain.langchain_executor import LangChainToolExecutor
from backend.core.memory import SharedMemoryStore
from backend.models.agent_models import CommandResult, UserPreferences, WorkspaceEmail, AvailabilityBlock
from backend.core.planner import plan_from_intent
from backend.core.preferences import PreferencesStore
from backend.services.raw_api_fallback import WorkspaceFallbackRouter
from backend.core.reply_generator import draft_reply_for_action
from backend.services.calendar_partner import CalendarService
from backend.services.docs_service_live import DocsService
from backend.services.gmail_partner import GmailService, extract_email_address
from backend.core.telemetry import TelemetryLogger


class AgentController:
    def __init__(
        self,
        telemetry: TelemetryLogger,
        workspace_wrapper: WorkspaceCLIWrapper | None = None,
        memory: SharedMemoryStore | None = None,
        langchain_agent: LangChainWorkspaceAgent | None = None,
        preferences_store: PreferencesStore | None = None,
    ) -> None:
        self.telemetry = telemetry
        self.workspace_wrapper = workspace_wrapper or WorkspaceCLIWrapper(
            fallback_handler=WorkspaceFallbackRouter().handle
        )
        self.memory = memory or SharedMemoryStore()
        self.langchain_agent = langchain_agent or LangChainWorkspaceAgent()
        self.langchain_executor = LangChainToolExecutor()
        self.preferences_store = preferences_store or PreferencesStore()
        self.gmail_service = GmailService(self.workspace_wrapper)
        self.calendar_service = CalendarService(self.workspace_wrapper)
        self.docs_service = DocsService(self.workspace_wrapper)

    def list_inbox(self) -> list[WorkspaceEmail]:
        self.telemetry.log("inbox_listed")
        return self.gmail_service.list_inbox()

    def list_inbox_details(self) -> dict[str, Any]:
        self.telemetry.log("inbox_listed")
        return self.gmail_service.list_inbox_details()

    def list_inbox_threads(self) -> list[dict[str, Any]]:
        """Group inbox messages by Gmail thread id for thread-first selection."""
        self.telemetry.log("inbox_threads_listed")
        emails = self.gmail_service.list_inbox()
        buckets: dict[str, list[WorkspaceEmail]] = {}
        for message in emails:
            key = (message.thread_id or message.email_id).strip() or "unknown"
            buckets.setdefault(key, []).append(message)

        threads: list[dict[str, Any]] = []
        for thread_id, messages in buckets.items():
            messages_sorted = sorted(
                messages,
                key=lambda m: (m.internal_date or "", m.email_id),
                reverse=True,
            )
            primary = messages_sorted[0]
            threads.append(
                {
                    "thread_id": thread_id,
                    "message_count": len(messages_sorted),
                    "latest_snippet": primary.snippet or primary.body,
                    "latest_subject": primary.subject,
                    "label_ids": sorted({label for m in messages_sorted for label in m.label_ids}),
                    "messages": messages_sorted,
                }
            )

        threads.sort(key=lambda row: str(row.get("thread_id", "")))
        return threads

    def respond_to_email(self, email_text: str, inbox_context: dict[str, str] | None = None) -> dict[str, Any]:
        task_id = str(uuid4())
        print(f"\n🚀 [AgentController] Processing new request (Task ID: {task_id})")
        inbox_context = inbox_context or {}
        self.telemetry.log("agent_turn_started")
        preferences = self.preferences_store.get()
        
        parsed = parse_email(email_text)
        print(f"✉️ [AgentController] Intent Extracted -> {parsed.intent_type} (Confidence: {parsed.confidence:.2f})")



        availability_blocks = []
        availability_source = None
        availability_error = None

        if parsed.intent_type in ("schedule_meeting", "set_deadline_reminder"):
            availability_blocks, availability_source, availability_error = self.calendar_service.list_availability(
                preferred_hour_start=preferences.preferred_hour_start,
                preferred_hour_end=preferences.preferred_hour_end,
            )
            print(f"[DEBUG] Initial availability_blocks: {availability_blocks}, source: {availability_source}, error: {availability_error}")

        if parsed.intent_type == "schedule_meeting" and parsed.participants:
            resolved_emails = []
            for p in parsed.participants:
                p_clean = p.lower().strip()
                if p_clean and p_clean != "you":
                    if "@" in p_clean:
                        resolved_emails.append(p_clean)
                    else:
                        resolved_emails.append(f"{p_clean}@iiitd.ac.in")
            
            for email in resolved_emails:
                blocks, s_source, error_reason = self.calendar_service.list_availability(
                    participant=email,
                    calendar=email,
                    preferred_hour_start=preferences.preferred_hour_start,
                    preferred_hour_end=preferences.preferred_hour_end,
                )
                print(f"[DEBUG] Availability for {email}: blocks={blocks}, source={s_source}, error={error_reason}")
                if blocks is not None:
                    if blocks:
                        availability_blocks.extend(blocks)
                    else:
                        availability_blocks.append(AvailabilityBlock(
                            participant=email,
                            start=datetime.now().replace(year=1971),
                            end=datetime.now().replace(year=1971),
                            error_reason=error_reason or "Fully booked (0 free slots found)"
                        ))
                else:
                    availability_blocks.append(AvailabilityBlock(
                        participant=email,
                        start=datetime.now().replace(year=1970),
                        end=datetime.now().replace(year=1970),
                        error_reason=error_reason or "API failed"
                    ))
                if s_source and s_source != "mock":
                    availability_source = s_source
                print(f"[DEBUG] Updated availability_blocks: {availability_blocks}")

        print(f"📅 [CalendarService] Fetched {len(availability_blocks)} availability blocks via '{availability_source}'")
        for block in availability_blocks:
            print(f"[DEBUG] Block: participant={getattr(block, 'participant', None)}, start={getattr(block, 'start', None)}, end={getattr(block, 'end', None)}, error_reason={getattr(block, 'error_reason', None)}")
        
        if not availability_blocks:
            from backend.utils.mock_data import sample_availability

            print("⚠️ [CalendarService] No availability found via API. Overriding with mock dates for fallback.")
            availability_blocks = sample_availability()
            availability_source = "mock"
            
        availability_context = self._availability_context(availability_blocks)
        
        print("🧠 [LangChain] Delegating execution strategy to LangChain workspace agent...")
        langchain_plan = self.langchain_agent.plan_email(email_text, availability_context)
        if langchain_plan:
            print(f"🧠✅ [LangChain] Tool Orchestration Plan Generated: {langchain_plan.get('tool_plan', [])}")
        else:
            print("🧠❌ [LangChain] Engine not enabled or unavailable.")
        
        if parsed.intent_type == "summarize_document":
            summary = self.docs_service.summarize(parsed.task_name or email_text, fallback_text=email_text)
            plan = {
                "intent": parsed,
                "action_type": "review_document_summary",
                "suggestions": [summary],
            }
        elif parsed.intent_type == "list_documents":
            docs = self.docs_service.list_documents(query=parsed.task_name or "")
            plan = {
                "intent": parsed,
                "action_type": "review_document_list",
                "suggestions": docs,
            }
        elif parsed.intent_type == "general_query":
            answer = "I'm not exactly sure about that, based on this email."
            if langchain_plan and langchain_plan.get("assistant_message"):
                answer = langchain_plan.get("assistant_message")
            else:
                from backend.llm.openai_responses import post_json_schema_response
                import os
                api_key = os.getenv("OPENAI_API_KEY")
                if api_key:
                    try:
                        resp = post_json_schema_response(
                            api_key=api_key,
                            model=os.getenv("OPENAI_INTENT_MODEL") or "gpt-4o-mini",
                            system_prompt="You are a helpful reading assistant. Give a clear, direct, short answer based on the email provided.",
                            user_content=email_text,
                            schema_block={
                                "name": "QueryAnswer",
                                "schema": {
                                    "type": "object",
                                    "properties": {"answer": {"type": "string"}},
                                    "required": ["answer"],
                                    "additionalProperties": False
                                }
                            }
                        )
                        answer = resp.get("answer", answer)
                    except Exception as e:
                        print(f"DEBUG LLM Exception answer gen: {e}")
                        pass
                
            plan = {
                "intent": parsed,
                "action_type": "general_query",
                "suggestions": [{"answer": answer}],
            }
        else:
            plan = plan_from_intent(
                parsed,
                availability_blocks,
                preferences=preferences,
                source_message=email_text,
            )
        intent_explanation = explain_intent(parsed)
        suggestion_explanation = explain_suggestion(plan["action_type"], plan["suggestions"])
        summary = f"{intent_explanation} {suggestion_explanation}".strip()
        tool_plan = []
        if isinstance(langchain_plan, dict):
            tool_plan = list(langchain_plan.get("tool_plan", []))
            assistant_message = langchain_plan.get("assistant_message")
            explanation = langchain_plan.get("explanation")
            llm_action_type = str(langchain_plan.get("action_type", "") or "")
            if (
                isinstance(assistant_message, str)
                and assistant_message.strip()
                and llm_action_type == plan["action_type"]
            ):
                summary = assistant_message
            if isinstance(explanation, str) and explanation.strip():
                parsed.explanation = explanation

        recipient_email = extract_email_address(inbox_context.get("sender", ""))
        
        # MOCK DIRECTORY: Organizational resolution for explicit manual intents lacking email context
        if not recipient_email and parsed.participants:
            resolved_emails = []
            for p in parsed.participants:
                p_clean = p.lower().strip()
                if p_clean and p_clean != "you":
                    if "@" in p_clean:
                        resolved_emails.append(p_clean)
                    else:
                        # Simulated directory resolution for same-domain contacts
                        resolved_emails.append(f"{p_clean}@iiitd.ac.in")
            if resolved_emails:
                recipient_email = ", ".join(resolved_emails)

        reply_draft = draft_reply_for_action(
            plan["action_type"],
            plan["suggestions"],
            recipient_email=recipient_email,
        )
        tool_trace = self.langchain_executor.execute(
            tool_plan,
            {
                "email_text": email_text,
                "parsed_intent": parsed,
                "availability_blocks": availability_blocks,
                "suggestions": plan["suggestions"],
                "preferences": preferences,
                "reply_draft": reply_draft,
            },
        )
        # Patch: If this is a document list, copy tool result to suggestions
        if plan["action_type"] == "review_document_list" and tool_trace:
            for step in tool_trace:
                if step.get("tool") in ("retrieve_google_docs", "retrieve_google_docs_list", "list_documents") and step.get("status") == "ok":
                    plan["suggestions"] = step.get("data", [])
                    break
        self.memory.put(
            "last_agent_turn",
            {
                "task_id": task_id,
                "email_text": email_text,
                "intent_type": parsed.intent_type,
                "action_type": plan["action_type"],
                "participants": parsed.participants,
                "tool_plan": tool_plan,
                "tool_trace": tool_trace,
                "availability_source": availability_source,
                "preferences": {
                    "preferred_hour_start": preferences.preferred_hour_start,
                    "preferred_hour_end": preferences.preferred_hour_end,
                    "preferred_meeting_duration": preferences.preferred_meeting_duration,
                },
            },
        )
        self.telemetry.log(
            "agent_turn_completed",
            task_id=task_id,
            intent_type=parsed.intent_type,
            action_type=plan["action_type"],
            used_langchain=bool(langchain_plan),
            tool_trace_steps=len(tool_trace),
            availability_source=availability_source,
        )
        thread_id = (inbox_context.get("thread_id") or "").strip()
        email_id = (inbox_context.get("email_id") or "").strip()
        return {
            "task_id": task_id,
            "intent": parsed,
            "action_type": plan["action_type"],
            "suggestions": plan["suggestions"],
            "assistant_message": summary,
            "reply_draft": reply_draft,
            "reply_recipient": recipient_email,
            "tool_plan": tool_plan,
            "tool_trace": tool_trace,
            "availability_source": availability_source,
            "preferences": preferences,
            "inbox_context": {"thread_id": thread_id, "email_id": email_id},
        }

    def execute_suggestion(self, action_type: str, payload: dict[str, str]) -> CommandResult:
        task_id = payload.get("task_id", "")
        self.telemetry.log("execution_requested", action_type=action_type, task_id=task_id)
        if action_type == "review_meeting_suggestions":
            invitees = [
                address.strip()
                for address in payload.get("invitees", "").split(",")
                if address.strip()
            ]
            result = self.calendar_service.create_event(
                title=payload.get("title", "Scheduled meeting"),
                start=payload.get("start", ""),
                end=payload.get("end", ""),
                invitees=invitees,
            )
        elif action_type == "review_reminder":
            result = self.calendar_service.create_reminder(
                title=payload.get("title", "Reminder"),
                reminder_at=payload.get("reminder_at", ""),
            )
        elif action_type == "review_document_summary":
            result = CommandResult(
                success=True,
                command=["local", "document-summary"],
                stdout="",
                stderr="",
                execution_layer="mock",
                parsed_payload={"status": "reviewed"},
            )
        elif action_type == "review_reply_draft":
            result = self.gmail_service.send_reply_draft(
                to=payload.get("to", ""),
                subject=payload.get("subject", "Workspace assistant reply"),
                body=payload.get("body", ""),
                thread_id=payload.get("thread_id", ""),
                message_id=payload.get("email_id", ""),
            )
        else:
            result = CommandResult(
                success=False,
                command=[],
                stdout="",
                stderr="Unsupported action type",
                execution_layer="mock",
                error_category="unsupported_action",
            )

        import os
        workspace_mode = os.getenv("WORKSPACE_DATA_MODE", "hybrid").lower()
        if workspace_mode == "live" and result.success and result.execution_layer == "mock" and action_type in {
            "review_meeting_suggestions",
            "review_reminder",
            "review_reply_draft",
        }:
            result = CommandResult(
                success=False,
                command=result.command,
                stdout=result.stdout,
                stderr=result.stderr or "The action only ran in mock mode, but WORKSPACE_DATA_MODE is 'live', so it was blocked.",
                execution_layer=result.execution_layer,
                parsed_payload=result.parsed_payload,
                error_category="mock_blocked",
            )

        self.memory.put(
            "last_execution",
            {
                "task_id": task_id,
                "action_type": action_type,
                "success": result.success,
                "execution_layer": result.execution_layer,
                "error_category": result.error_category,
            },
        )
        self.telemetry.log(
            "execution_completed",
            task_id=task_id,
            action_type=action_type,
            success=result.success,
            execution_layer=result.execution_layer,
            error_category=result.error_category,
        )
        return result

    def log_review_action(self, task_id: str, action_type: str, decision: str) -> dict[str, str]:
        self.telemetry.log(
            "review_action",
            task_id=task_id,
            action_type=action_type,
            decision=decision,
        )
        return {"status": "ok", "task_id": task_id, "decision": decision}

    def get_preferences(self) -> UserPreferences:
        return self.preferences_store.get()

    def update_preferences(self, preferences: UserPreferences) -> UserPreferences:
        self.telemetry.log(
            "preferences_updated",
            preferred_hour_start=preferences.preferred_hour_start,
            preferred_hour_end=preferences.preferred_hour_end,
            preferred_meeting_duration=preferences.preferred_meeting_duration,
        )
        return self.preferences_store.put(preferences)

    @staticmethod
    def _availability_context(blocks: list[Any]) -> str:
        lines = []
        for block in blocks:
            participant = getattr(block, "participant", "unknown")
            start = getattr(block, "start", "")
            end = getattr(block, "end", "")
            error_reason = getattr(block, "error_reason", "")
            if error_reason:
                lines.append(f"{participant}: {error_reason}")
            elif getattr(start, "year", 2000) == 1970:
                lines.append(f"{participant}: Availability unknown (API failed)")
            elif getattr(start, "year", 2000) == 1971:
                lines.append(f"{participant}: Fully booked (0 free slots found)")
            else:
                lines.append(f"{participant}: {start} to {end}")
        return "\n".join(lines)
