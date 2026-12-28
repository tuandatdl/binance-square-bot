# Editing a document

Run scripts/inject.py on an editable copy. Omit the toolbar for final pages with --no-creator-tools. The toolbar supports inline text, accent changes, undo, redo and Save As. Save As keeps the editor in an editable copy via a file picker or download. Copy and Clean HTML produce a snapshot without editing controls or previous text. Open saved HTML and recheck it before exporting.

Assign id and data-section-id at authoring time. Mark protected sections with data-locked. Bind numbers and claims before injecting. Linked content and charts require source changes and regeneration. See references/production.md for baseline verification. A file saved in another location does not automatically replace its original.
