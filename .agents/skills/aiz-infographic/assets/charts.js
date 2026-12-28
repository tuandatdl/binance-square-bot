/* Offline SVG charts. Rebuild geometry from the document, never from a saved frame. */
(() => {
  const figures = [...document.querySelectorAll('figure[data-chart], .xy-chart, [data-chart][data-ids]')];
  if (!figures.length) return;
  const svgNS = 'http://www.w3.org/2000/svg';
  function add(parent, name, attrs = {}, text) {
    const n = name === 'svg' || parent.namespaceURI === svgNS
      ? document.createElementNS(svgNS, name) : document.createElement(name);
    Object.entries(attrs).forEach(([k, v]) => n.setAttribute(k, v));
    if (text !== undefined) n.textContent = text;
    parent.append(n);
    return n;
  }
  const split = raw => raw ? raw.split(',').map(s => s.trim()) : [];
  function number(v) {
    if (v == null || String(v).trim() === '') return null;
    if (!Number.isFinite(Number(v))) throw Error('Non-numeric input');
    return Number(v);
  }
  function formatted(f) {
    if (f.value == null) return 'Not reported';
    const value = f.precision == null && !f.grouping ? String(f.value)
      : Number(f.value).toLocaleString('en-US', {useGrouping: !!f.grouping,
        minimumFractionDigits: f.precision ?? (String(f.value).split('.')[1] || '').length,
        maximumFractionDigits: f.precision ?? 20});
    return (f.prefix || '') + value + (f.suffix ?? (['%','pp'].includes(f.unit) ? f.unit : ''));
  }
  const accent = 'var(--accent-1, #ee913b)';
  const secondary = 'var(--accent-2, #669edb)';
  const ink = 'var(--text-primary, currentColor)';
  function read(fig) {
    const d = fig.dataset;
    const type = d.chart || d.type || 'line';
    const labels = split(d.labels);
    const facts = d.ids ? JSON.parse(document.getElementById('aiz-data').textContent).facts : {};
    const ids = split(d.ids), xs = split(d.xIds);
    const list = ids.length ? ids.map(i => facts[i]) : split(d.values).map(value =>
      ({value:value || null, prefix:d.prefix, suffix:d.unit}));
    if (!list.length || (labels.length && labels.length !== list.length)) throw Error('Check chart labels and values');
    const parts = ['pie','donut','segmented','waffle'].includes(type);
    const rows = list.map((f,i) => {
      const v = number(f.value);
      const x = xs.length ? number(facts[xs[i]].value) : null;
      const label = labels[i] || f.label || ids[i] || String(i+1);
      const shade = Math.round(100 - 70*i/Math.max(1,list.length-1));
      const color = parts ? 'color-mix(in srgb,' + accent + ' ' + shade + '%,var(--canvas,#fff))'
        : v < 0 ? secondary : accent;
      return {id:ids[i] || String(i), label, v, x, color, text:formatted(f),
        xt:xs.length ? formatted(facts[xs[i]]) : ''};
    });
    let values = rows.map(r => r.v).filter(v => v != null);
    if (!values.length) throw Error('No reported chart values');
    if (parts && (values.length !== rows.length || values.some(v => v<0) || !values.some(Boolean)))
      throw Error('Invalid allocation');
    if (type === 'waterfall') {
      values = [0];
      let total = 0;
      rows.forEach((r,i) => {
        if (r.v == null) throw Error('Incomplete waterfall');
        r.from = i === rows.length-1 ? 0 : total;
        r.to = r.from + r.v;
        total = r.to;
        values.push(r.from,r.to);
      });
    }
    if (['scatter','slope'].includes(type)) {
      if (xs.length !== rows.length || rows.some(r => r.x == null || r.v == null)) throw Error('Paired chart requires complete x and y values');
      if (type === 'slope') values.push(...rows.map(r => r.x));
    }
    const min = number(d.min) ?? Math.min(...values,0);
    const max = number(d.max) ?? Math.max(...values,0);
    if (Math.min(...values)<min || Math.max(...values)>max || min>max ||
      (['bar','column','waterfall'].includes(type) && (min>0 || max<0))) throw Error('Chart range excludes values or baseline');
    return {fig,type,rows,parts,min,max,group:d.scaleGroup};
  }
  function render({fig,type,rows,parts,min,max}) {
    const n = rows.length;
    const W = Math.max(100, fig.clientWidth);
    const H = type === 'bar' ? 38*n+16 : type === 'segmented' ? 48
      : parts ? Math.min(W,248) : Number(fig.dataset.height) || Math.min(380, Math.max(210,W*.48));
    const domain = max-min || 1;
    const total = rows.reduce((a,r)=>a+r.v,0);
    const Y = v => 14+(max-v)*(H-28)/domain;
    const X = v => 12+(v-min)*(W-24)/domain;
    const mid = i => (i+.5)*W/n;
    const indexed = ['column','waterfall','area','line'].includes(type);
    const aligned = indexed && n*124 <= W;
    const step = W/n;
    fig.replaceChildren();
    const svg = add(fig,'svg',{viewBox:'0 0 '+W+' '+H, width:'100%',height:H,
      style:'display:block;max-width:100%;height:auto',role:'img','aria-label':fig.getAttribute('aria-label')||type});
    const line = (x1,y1,x2,y2,stroke=ink,width=1,opacity=.27) =>
      add(svg,'line',{x1,y1,x2,y2,stroke,opacity,'stroke-width':width});
    const mark = (r,measure) => ({'data-mark':r.id,'data-value':r.v,fill:r.color,
      ...(measure ? {'data-measure':measure} : {})});
    const dot = (r,cx,cy) => add(svg,'circle',{...mark(r),cx,cy,r:4,stroke:ink,'stroke-width':1});
    const letters = (x,y,text) => add(svg,'text',{x,y,fill:ink,'font-size':14,'text-anchor':'middle'},text);
    if (parts) {
      let offset = 0;
      const counts = rows.map(r=>Math.floor(100*r.v/total));
      const priority = rows.map((r,i)=>({i,f:100*r.v/total-counts[i]})).sort((a,b)=>b.f-a.f);
      priority.slice(0,100-counts.reduce((a,b)=>a+b,0)).forEach(({i})=>counts[i]++);
      rows.forEach((r,i)=>{
        const frac = r.v / total;
        if (type === 'segmented') {
          add(svg,'rect',{...mark(r,'width'),x:offset*W,y:4,width:W*frac,height:H-8});
        } else if (type === 'waffle') {
          const g = add(svg,'g',mark(r));
          const size = H/10;
          const start = counts.slice(0,i).reduce((a,b)=>a+b,0);
          for(let j=start;j<start+counts[i];j++)
            add(g,'rect',{x:(W-H)/2+(j%10)*size+1,y:Math.floor(j/10)*size+1,width:size-2,height:size-2,rx:2});
        } else {
          const radius = (type==='pie' ? .24 : .375)*H;
          const width = (type==='pie' ? .48 : .19)*H;
          add(svg,'circle',{...mark(r),cx:W/2,cy:H/2,r:radius,fill:'none',stroke:r.color,'stroke-width':width,
            pathLength:1,'stroke-dasharray':frac+' '+(1-frac),'stroke-dashoffset':-offset,
            transform:'rotate(-90 '+W/2+' '+H/2+')'});
        }
        offset+=frac;
      });
    } else if (type==='bar') {
      line(X(0),0,X(0),H);
      rows.forEach((r,i)=>{
        if (r.v!=null) add(svg,'rect',{...mark(r,'width'),x:X(Math.min(0,r.v)),y:10+38*i,
          width:Math.abs(X(r.v)-X(0)),height:23,rx:2});
      });
    } else if (['scatter','slope'].includes(type)) {
      const lo = Math.min(...rows.map(r=>r.x)), hi=Math.max(...rows.map(r=>r.x));
      line(12,14,12,H-14);
      line(12,H-14,W-12,H-14);
      rows.forEach((r,i)=>{
        if(type==='slope') {
          r.color = i%2 ? secondary : accent;
          line(12,Y(r.x),W-12,Y(r.v),r.color,3,1);
          add(svg,'circle',{cx:12,cy:Y(r.x),r:4,fill:r.color});
          dot(r,W-12,Y(r.v));
        } else {
          const cx = 12+(W-24)*(r.x-lo)/(hi-lo||1);
          dot(r,cx,Y(r.v));
          letters(Math.min(W-10,cx+10),Math.max(14,Y(r.v)-6),i+1);
        }
      });
    } else if (['line','area','column','waterfall'].includes(type)) {
      const base = Y(Math.max(min,Math.min(max,0)));
      line(0,base,W,base);
      rows.forEach((r,i)=>{
        if(r.v==null) return;
        const x=mid(i);
        const prev=rows[i-1];
        if(['column','waterfall'].includes(type)) {
          const w = Math.min(step*.68,126);
          const from=Y(r.from ?? 0), to=Y(r.to ?? r.v);
          if(type==='waterfall' && i)
            line(mid(i-1)+w/2,Y(prev.to),x-w/2,Y(prev.to),ink,1.4,.65);
          add(svg,'rect',{...mark(r,'height'),x:x-w/2,y:Math.min(from,to),width:w,height:Math.abs(to-from),rx:2});
        } else {
          if(prev && prev.v!=null) {
            if(type==='area') add(svg,'polygon',{points:[[mid(i-1),base],[mid(i-1),Y(prev.v)],[x,Y(r.v)],[x,base]].map(a=>a.join(',')).join(' '),fill:accent,opacity:.14});
            line(mid(i-1),Y(prev.v),x,Y(r.v),accent,3,1);
          }
          dot(r,x,Y(r.v));
        }
      });
    } else throw Error('Unknown chart type ' + type);
    if(indexed && !aligned && step>=22) {
      svg.setAttribute('viewBox','0 0 '+W+' '+(H+24));
      svg.setAttribute('height',H+24);
      rows.forEach((r,i)=>letters(mid(i),H+14,i+1));
    }
    const layout = aligned ? 'grid-template-columns:repeat('+n+',minmax(0,1fr));text-align:center;gap:0;'
      : 'grid-template-columns:repeat(auto-fit,minmax(min(100%,140px),1fr));gap:12px 16px;';
    const list = add(fig,'div',{role:'list',style:'display:grid;'+layout+'margin-top:16px;font-size:var(--chart-label-size,15px);line-height:1.35;color:'+ink});
    rows.forEach((r,i)=>{
      const item=add(list,'div',{role:'listitem',style:'min-width:0;overflow-wrap:anywhere'});
      add(item,'span',{style:'display:inline-block;width:10px;height:10px;margin-right:8px;background:'+r.color});
      add(item,'span',{},((type==='scatter' || type==='bar' || indexed && !aligned) ? (i+1)+'. ' : '') + r.label);
      const value=add(item,'div',{style:'font-size:1.18em;font-variant-numeric:tabular-nums;font-weight:700'});
      if(r.xt) add(value,'span',{'data-fact':split(fig.dataset.xIds)[i]},r.xt);
      if(r.xt) add(value,'span',{},type==='slope' ? ' → ' : ' / ');
      add(value,'span',{'data-label-id':r.id},r.text);
    });
    fig.dataset.canvasReady='true';
    delete fig.dataset.chartError;
  }
  function failed(fig,error) {
    fig.dataset.canvasReady='false';
    fig.dataset.chartError=error.message;
    fig.textContent='Chart unavailable. '+error.message;
  }
  const charts=[];
  for(const fig of figures) {
    try { charts.push(read(fig)); } catch(error) { failed(fig,error); }
  }
  const widths = new WeakMap();
  charts.forEach(chart=>{
    if(chart.group) {
      const peers=charts.filter(c=>c.group===chart.group);
      chart.min=Math.min(...peers.map(c=>c.min));
      chart.max=Math.max(...peers.map(c=>c.max));
    }
    const draw=()=>{
      if(widths.get(chart.fig)===chart.fig.clientWidth) return;
      widths.set(chart.fig,chart.fig.clientWidth);
      try {render(chart);} catch(error) {failed(chart.fig,error);}
    };
    draw();
    new ResizeObserver(draw).observe(chart.fig);
  });
})();
