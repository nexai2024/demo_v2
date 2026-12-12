"""Built-in starter flows for the template gallery.

Each template is a plain data record: a name, a short summary, a draft line the
Studio can show, and a list of steps shaped like ``server.Step``. Creating a
project from a template copies those steps in, so the user only has to point the
demo at their own product and record it.

Steps are deliberately generic. They use ``text=`` selectors with
``label_alternatives`` because the same control changes its wording as an app
changes state ("Add first property" becomes "Manage properties"). Selectors are
a starting point, not a promise: run Capture next or the preflight check before
the first recording, and use Fix with AI on anything that does not match.
"""


def _step(action: str, caption: str, voiceover: str, /, **fields) -> dict:
    # Positional only, so a step can override its caption or voiceover in fields.
    step = {"action": action, "caption": caption, "voiceover": voiceover}
    step.update(fields)
    return step


def _tour() -> dict:
    return {
        "id": "onboarding-tour",
        "name": "First-run product tour",
        "summary": "The first five minutes: open the dashboard, make the first item, then show where settings live.",
        "category": "Onboarding",
        "tags": ["onboarding", "first run", "dashboard"],
        "draft": (
            "Product tour for a new user\n"
            "- Open the app and let the dashboard settle\n"
            "- Follow the main call to action\n"
            "- Create the first item\n"
            "- Show the item in its list\n"
            "- End on settings, where the rest of the product lives"
        ),
        "steps": [
            _step("goto", "Open the app", "This is the first screen every new user sees.", url="", wait_ms=1200),
            _step("wait", "Let the page settle", "Give the page a moment so the frame is sharp.", wait_ms=1500),
            _step("click", "Start from the main call to action",
                  "The tour starts where the product wants the user to go.",
                  selector='text="Get started"',
                  label_alternatives=["Let's go", "Start tour", "Start setup"],
                  caption="One clear next step on the first screen."),
            _step("click", "Create the first item",
                  "Every product has a first thing to make.",
                  selector='text="Create your first project"',
                  label_alternatives=["New project", "Create project", "Add project"]),
            _step("type", "Name the new item",
                  "The name field is the only thing this step needs.",
                  selector='input[placeholder*="name" i]',
                  fallback_selectors=['[name="name"]', 'input[type="text"]'],
                  text="My first project"),
            _step("click", "Save it",
                  "One click turns the form into a real item.",
                  selector='text="Create"',
                  label_alternatives=["Save", "Add", "Create project"]),
            _step("wait", "Show the new item", "The result is the proof the demo promised.", wait_ms=1800),
            _step("click", "Open settings",
                  "The last stop is where the user finishes the setup.",
                  selector='text="Settings"',
                  label_alternatives=["Workspace settings", "Preferences"]),
        ],
    }


def _signup() -> dict:
    return {
        "id": "signup-flow",
        "name": "Sign-up and first login",
        "summary": "The shortest path from the landing page to a signed-in account.",
        "category": "Growth",
        "tags": ["signup", "auth", "conversion"],
        "draft": (
            "Sign-up walkthrough\n"
            "- Show the landing page\n"
            "- Open the sign-up form\n"
            "- Type the email and the password\n"
            "- Submit and show the signed-in welcome screen"
        ),
        "steps": [
            _step("goto", "Open the landing page", "Start where a new visitor starts.", url="", wait_ms=1200),
            _step("click", "Open the sign-up form",
                  "The form is one click from the hero.",
                  selector='text="Sign up"',
                  label_alternatives=["Create account", "Get started", "Start free"]),
            _step("type", "Type an email address",
                  "Use a test address, never a real customer.",
                  selector='input[type="email"]',
                  fallback_selectors=['input[name="email"]', 'input[placeholder*="email" i]'],
                  text="ada@example.com"),
            _step("type", "Type a password",
                  "Mark the step sensitive so the value is masked in exports.",
                  selector='input[type="password"]',
                  text="SuperSecretPassword!", sensitive=True),
            _step("click", "Create the account",
                  "The submit button carries the wording of the form.",
                  selector='text="Create account"',
                  label_alternatives=["Sign up", "Continue", "Create my account"]),
            _step("wait", "Show the signed-in screen", "The account exists; the demo can stop here.", wait_ms=2000),
        ],
    }


def _billing() -> dict:
    return {
        "id": "billing-upgrade",
        "name": "Upgrade to a paid plan",
        "summary": "From the billing page to the plan picker, with the price on screen.",
        "category": "Billing",
        "tags": ["billing", "upgrade", "pricing"],
        "draft": (
            "Upgrade flow\n"
            "- Open billing\n"
            "- Show the current plan\n"
            "- Open the plan picker\n"
            "- Choose the paid plan\n"
            "- Stop at the payment form"
        ),
        "steps": [
            _step("goto", "Open the billing page", "This is the page a buyer asks about.", url="", wait_ms=1200),
            _step("click", "Open the plan list",
                  "Plans usually sit behind one tab.",
                  selector='text="Billing"',
                  label_alternatives=["Plans", "Subscription", "Plan"]),
            _step("wait", "Show the current plan", "Name the plan the viewer is on now.", wait_ms=1400),
            _step("click", "Open the plan picker",
                  "The upgrade button is the moment of decision.",
                  selector='text="Upgrade"',
                  label_alternatives=["Change plan", "Choose plan", "Upgrade plan"]),
            _step("click", "Pick the paid plan",
                  "Use the plan name the product shows.",
                  selector='text="Pro"',
                  label_alternatives=["Growth", "Team", "Business"]),
            _step("click", "Continue to payment",
                  "Stop at the payment form; never enter card details in a demo.",
                  selector='text="Continue"',
                  label_alternatives=["Continue to payment", "Next", "Checkout"]),
            _step("wait", "Hold on the confirmation", "Leave the price and the plan on screen.", wait_ms=1600),
        ],
    }


def _admin() -> dict:
    return {
        "id": "admin-setup",
        "name": "Admin setup",
        "summary": "Where a workspace owner adds people, roles and defaults.",
        "category": "Admin",
        "tags": ["admin", "team", "roles"],
        "draft": (
            "Admin setup\n"
            "- Open workspace settings\n"
            "- Show the members list\n"
            "- Invite one teammate\n"
            "- Show the role picker\n"
            "- Finish on the saved invite"
        ),
        "steps": [
            _step("goto", "Open the workspace", "Start on the screen an owner uses every day.", url="", wait_ms=1200),
            _step("click", "Open settings",
                  "Settings sit in the sidebar or the avatar menu.",
                  selector='text="Settings"',
                  label_alternatives=["Admin", "Workspace settings", "Preferences"]),
            _step("click", "Show the members list",
                  "The team page proves the workspace is shared.",
                  selector='text="Members"',
                  label_alternatives=["Team", "People", "Users"]),
            _step("click", "Start an invite",
                  "One button adds a person.",
                  selector='text="Invite"',
                  label_alternatives=["Add member", "Invite people", "Add people"]),
            _step("type", "Type the invite address",
                  "Use a test address for the demo.",
                  selector='input[type="email"]',
                  fallback_selectors=['input[name="email"]', 'input[placeholder*="email" i]'],
                  text="teammate@example.com"),
            _step("click", "Send the invite",
                  "The confirmation is the end of the flow.",
                  selector='text="Send invite"',
                  label_alternatives=["Invite", "Send", "Add member"]),
            _step("wait", "Show the saved member", "The row appears with the role next to it.", wait_ms=1600),
        ],
    }


def _first_item() -> dict:
    return {
        "id": "first-item",
        "name": "Create the first item",
        "summary": "The empty state to the first real item, including a button that changes its name.",
        "category": "Onboarding",
        "tags": ["empty state", "labels", "first item"],
        "draft": (
            "First item flow\n"
            "- Open the list, which starts empty\n"
            "- Use the empty-state button\n"
            "- Name the item and save\n"
            "- Show the filled list\n"
            "- Open the same action again, now called Manage properties"
        ),
        "steps": [
            _step("goto", "Open the empty list", "The empty state is the best place to start a tour.", url="", wait_ms=1200),
            _step("wait", "Show the empty state", "Let the viewer read the empty state.", wait_ms=1400),
            _step("click", "Use the empty-state button",
                  "This button says “Add first property” only while the list is empty.",
                  selector='text="Add first property"',
                  label_alternatives=["Manage properties", "Add property", "Add your first property"]),
            _step("type", "Name the item",
                  "The first item needs a name and nothing else.",
                  selector='input[name="name"]',
                  fallback_selectors=['input[placeholder*="name" i]', 'input[type="text"]'],
                  text="12 Oak Street"),
            _step("click", "Save the item",
                  "Saving turns the empty state into a list.",
                  selector='text="Save"',
                  label_alternatives=["Create", "Add", "Done"]),
            _step("wait", "Show the list with one row", "One row is enough to prove the flow.", wait_ms=1600),
            _step("click", "Open the same action again",
                  "After the first item the same control says “Manage properties”.",
                  selector='text="Manage properties"',
                  label_alternatives=["Add first property", "Properties", "Manage"]),
        ],
    }


def _invite() -> dict:
    return {
        "id": "invite-team",
        "name": "Invite a teammate",
        "summary": "A short growth loop: from the team page to a sent invite.",
        "category": "Growth",
        "tags": ["invite", "team", "loop"],
        "draft": (
            "Invite loop\n"
            "- Open the team page\n"
            "- Start an invite\n"
            "- Type the address\n"
            "- Pick a role\n"
            "- Send it"
        ),
        "steps": [
            _step("goto", "Open the team page", "This is the page that grows the account.", url="", wait_ms=1200),
            _step("click", "Start an invite",
                  "The invite button is the start of the loop.",
                  selector='text="Invite"',
                  label_alternatives=["Invite people", "Add member", "Add people"]),
            _step("type", "Type the address",
                  "A test address keeps the demo clean.",
                  selector='input[type="email"]',
                  fallback_selectors=['input[name="email"]', 'input[placeholder*="email" i]'],
                  text="teammate@example.com"),
            _step("click", "Pick the role",
                  "The role picker shows the product has permissions.",
                  selector='text="Member"',
                  label_alternatives=["Admin", "Editor", "Viewer"]),
            _step("click", "Send the invite",
                  "The confirmation closes the loop.",
                  selector='text="Send"',
                  label_alternatives=["Send invite", "Invite", "Add"]),
            _step("wait", "Show the pending invite", "The row proves the invite went out.", wait_ms=1500),
        ],
    }


def _branding() -> dict:
    return {
        "id": "branding-settings",
        "name": "Branding settings",
        "summary": "Change the accent and the captions, and let the preview follow.",
        "category": "Admin",
        "tags": ["brand", "settings", "preview"],
        "draft": (
            "Branding flow\n"
            "- Open settings\n"
            "- Open branding\n"
            "- Pick a new accent\n"
            "- Turn the watermark off\n"
            "- Show the preview"
        ),
        "steps": [
            _step("goto", "Open the product", "Start on the screen that leads to settings.", url="", wait_ms=1200),
            _step("click", "Open settings",
                  "Settings hold the brand controls.",
                  selector='text="Settings"',
                  label_alternatives=["Preferences", "Workspace settings", "Admin"]),
            _step("click", "Open branding",
                  "Branding is its own page in most products.",
                  selector='text="Brand"',
                  label_alternatives=["Branding", "Appearance", "Theme"]),
            _step("click", "Pick a new accent",
                  "One click shows the product changing colour.",
                  selector='[data-testid="accent"]',
                  fallback_selectors=['input[type="color"]', 'button[aria-label*="colour" i]']),
            _step("click", "Turn the watermark off",
                  "A toggle proves the change is real.",
                  selector='text="Watermark"',
                  label_alternatives=["Show watermark", "Logo watermark"]),
            _step("wait", "Show the preview", "The preview updates as the setting changes.", wait_ms=1600),
        ],
    }


def _announcement() -> dict:
    return {
        "id": "announcement",
        "name": "What's new announcement",
        "summary": "A release note as a demo: open the change, scroll it, end on the benefit.",
        "category": "Announcement",
        "tags": ["release notes", "changelog", "launch"],
        "draft": (
            "Release announcement\n"
            "- Open the page with the new feature\n"
            "- Scroll to the new section\n"
            "- Hover the new control\n"
            "- End on the benefit line"
        ),
        "steps": [
            _step("goto", "Open the new feature", "Start on the screen that shows the change.", url="", wait_ms=1200),
            _step("wait", "Show the first view", "Let the viewer read before the page moves.", wait_ms=1400),
            _step("scroll", "Scroll to the new section", "The scroll shows there is more to see.", amount=640),
            _step("hover", "Hover the new control",
                  "A hover shows the detail without a click.",
                  selector='text="New"',
                  label_alternatives=["Beta", "What's new", "Updated"]),
            _step("scroll", "Scroll to the benefit", "End on the line that says why it matters.", amount=420),
            _step("wait", "Hold the last frame", "Give the last frame time to land.", wait_ms=1800),
        ],
    }


_TEMPLATES = (_tour(), _signup(), _billing(), _admin(), _first_item(), _invite(), _branding(), _announcement())


def catalog() -> list[dict]:
    """Every template, without the steps: what the gallery shows."""
    return [
        {
            "id": t["id"],
            "name": t["name"],
            "summary": t["summary"],
            "category": t["category"],
            "tags": list(t.get("tags") or []),
            "step_count": len(t["steps"]),
        }
        for t in _TEMPLATES
    ]


def get_template(template_id: str) -> dict | None:
    for template in _TEMPLATES:
        if template["id"] == template_id:
            return template
    return None


def categories() -> list[str]:
    seen: list[str] = []
    for template in _TEMPLATES:
        if template["category"] not in seen:
            seen.append(template["category"])
    return seen
