# Circular Flow Snippet

Cyclical process where output feeds back into input. The "flywheel" — endless loop, no starting point, each step amplifies the next.

## When to use

- Operating cycles (plan, deliver, assess, improve)
- Continuous improvement
- Economic cycles
- Community growth loops
- Engagement / habit loops

## Slot fit

| Canvas | Slot | Notes |
|---|---|---|
| poster | centerpiece | Best — rings need symmetric square space |
| bento-box | card-tall (square) | Compact 4-node flywheel |
| editorial | body-column | Inline radial figure |

## Required elements

`connectors.md` (curved arrows), `text.md`, `layout.md`, `decorative.md`, `icons.md`. Optional `data-widgets.md`.

## HTML pattern

For three to six steps, generate the nodes and arcs from one list. The example uses circles on a 480-unit square. A chord between adjacent points has length `2R sin(angle/2)`, so trim each end by `2 asin(nodeRadius / (2R))` radians. This places the tip at the next circle, including the final return. Use a unique marker ID for each ring.

```html
<figure class="cycle">
  <svg viewBox="0 0 480 480" role="img" aria-label="Continuous improvement cycle" style="display:block;width:100%;max-width:480px;margin:auto">
    <defs><marker id="cycle-tip" markerWidth="8" markerHeight="8" refX="8" refY="4" orient="auto">
      <path d="M0 0L8 4L0 8Z" fill="var(--text-secondary)"/>
    </marker></defs>
    <g class="ring"></g>
  </svg>
  <ol><li>Plan</li><li>Deliver</li><li>Assess</li><li>Improve</li></ol>
</figure>
<script>
document.querySelectorAll('.cycle').forEach((figure) => {
  const ring = figure.querySelector('.ring');
  const steps = [...figure.querySelectorAll('li')];
  const R = 168, r = 56, step = 2 * Math.PI / steps.length;
  const trim = 2 * Math.asin(r / (2 * R));
  const xy = a => [240 + R * Math.cos(a), 240 + R * Math.sin(a)];
  function mark(tag, attrs, value) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k,v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (value) node.textContent = value;
    ring.append(node);
  }
  ring.replaceChildren();
  steps.forEach((item, i) => {
    const a = i * step - Math.PI / 2;
    const [cx,cy] = xy(a);
    mark('path', {d:'M'+xy(a+trim)+' A168 168 0 0 1 '+xy(a+step-trim),
      stroke:'var(--text-secondary)', 'stroke-width':2, fill:'none', 'marker-end':'url(#cycle-tip)'});
    mark('circle', {cx,cy,r,fill:'var(--panel)',stroke:'var(--accent-1)'});
    mark('text', {x:cx,y:cy,'text-anchor':'middle','dominant-baseline':'middle',
      'font-family':'var(--font-body)','font-size':24,fill:'var(--text-primary)'},String(i+1));
  });
});
</script>
```

Use numbers and a readable ordered key for long names. If displayed below 240 CSS px, keep the list with a return note instead of squeezing the ring. Above six stages, split by actual subcycles or use a labeled sequence with an explicit return.

## Composition rules

- All arrows go the same direction (clockwise OR counter-clockwise). Mixed = destroys cycle reading.
- Central element optional but powerful: the organization, product or user that benefits.
- Short labels (1-2 words per node).
- No start/end marker — cycle is cyclical.
- Square aspect.

## Anti-patterns

- One-way processes → use `process-flow`.
- Breaking the cycle (step 3 sometimes doesn't lead to step 4) — not a flywheel.
- Long text inside ring center — keep it short, ring is the message.
