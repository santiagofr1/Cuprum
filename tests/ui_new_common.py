"""What the browser tests of the interface share: where things are and how to get there."""


def ready(page, timeout=90000):
    """The board is drawn and the settings are read."""
    page.wait_for_function("window.cuprum && window.cuprum.viewer.board", timeout=timeout)
    page.wait_for_selector("#save", state="attached", timeout=timeout)


def step(page, name):
    page.locator(".work > nav button", has_text=name).click()


def tab(page, name):
    """A tab of Setup."""
    step(page, "Setup")
    page.get_by_role("tab", name=name, exact=True).click()


def group(page, name):
    """A group of checks in Review."""
    step(page, "Review")
    page.locator(f".review-list #groups button[data-group='{name}']").click()


def layer_box(page, label):
    """A box of the layer panel, opening the panel if it is closed."""
    button = page.get_by_role("button", name="Layers")
    if button.get_attribute("aria-expanded") == "false":
        button.click()
    return page.locator(".layer-panel label", has_text=label).locator("input")


def run(page, timeout=300000):
    """Press Run and wait until the results are on show."""
    page.click("#run-btn")
    page.wait_for_selector("#run-progress")
    page.wait_for_selector("#run-progress", state="detached", timeout=timeout)
    page.wait_for_selector("#report-open")
