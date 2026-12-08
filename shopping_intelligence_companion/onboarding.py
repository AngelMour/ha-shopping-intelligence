"""Consumer onboarding preview; no authorization or collection side effects."""
def onboarding_section(rows):
    has_walmart = any(row.get("retailer") == "walmart" for row in rows)
    account_status = "Account label created" if has_walmart else "Not started"
    return f"""<section aria-label="Walmart setup"><h2>Get started with Walmart</h2>
    <p>Set up your household shopping history. This preview does not yet connect your Walmart account or install a collector.</p>
    <ol>
    <li><strong>Create your account label</strong> · {account_status}. Use the Add account form below.</li>
    <li><strong>Sign in to Walmart</strong> · <a href="https://www.walmart.com/orders" target="_blank" rel="noopener noreferrer">Open Walmart purchase history</a>. Enter credentials only on Walmart's website.</li>
    <li><strong>Connect receipt collector</strong> · Follow the <a href="https://github.com/AngelMour/ha-shopping-intelligence/blob/main/docs/walmart-import.md#set-up-the-collector-on-windows" target="_blank" rel="noopener noreferrer">Windows collector setup</a>. Pairing is a separate step.</li>
    <li><strong>Choose history and schedule</strong> · Not available until collector connection is verified.</li>
    <li><strong>Verify first import</strong> · Not verified by this setup preview.</li>
    </ol><p>Existing separately configured synchronization is unaffected. Creating a label or opening Walmart does not authorize this app.</p>
    </section>"""
