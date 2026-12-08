"""Read both the webhook and history representations of a chat message."""
def message_fields(row):
    content = row.get("content")
    sender = row.get("sender_type") or row.get("senderType")
    agent = row.get("agent")
    status = row.get("status")
    if isinstance(status, dict):
        status = next((name for name in ("read", "delivered", "sent")
                       if isinstance(status.get(name), dict) and status[name].get("isCompleted")), None)
    if isinstance(content, dict):
        text = content.get("value") or content.get("transcript")
        if not text and content.get("messageType") not in (None, "text"):
            text = "[" + str(content["messageType"]) + "]"
    else:
        text = content
    return dict(message_text=text, sender_type=sender, status=status,
                sender_name=row.get("sender_name") or row.get("senderName") or
                (agent.get("name") if isinstance(agent, dict) else None))
