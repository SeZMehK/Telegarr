# Alerts

Telegarr posts as you, so Telegram doesn't alert you to its messages. Under **Settings > Connect** it can
send alerts to:

- **Discord:** paste a webhook address from **Server Settings > Integrations > Webhooks**.
  You can set the name and avatar here, or leave them empty to use the webhook's own.
- **Home Assistant:** paste `http://<home assistant>:8123/api/webhook/<your-id>`, and add an automation
  that uses the same ID. Change the notify action to your phone's:

```yaml
alias: Telegarr alert
triggers:
  - trigger: webhook
    webhook_id: your-id        # make it long and hard to guess
    allowed_methods: [POST]
    local_only: true
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "{{ trigger.json.title }}"
      message: "{{ trigger.json.video }} {{ trigger.json.message }}"
      data:
        url: "{{ trigger.json.link }}"
        clickAction: "{{ trigger.json.link }}"
```

Home Assistant says yes to any webhook ID, so a passed test only counts once your phone buzzes.

[Back to the README](../README.md)
