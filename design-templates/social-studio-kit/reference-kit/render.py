"""Example Django + Playwright renderer. Run in an isolated worker, not a web request."""
from pathlib import Path
import json, re, base64
from django.template import Engine, Context
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
REGISTRY = json.loads((ROOT / 'manifest.json').read_text())
TEMPLATES = {t['id']: t for t in REGISTRY['templates']}
COLORS = ('brand_primary','on_primary','brand_highlight','brand_surface','brand_text')
# Pass only trusted, server-ingested and transcoded raster bytes, never raw remote URLs.
def image_data_uri(value):
    if not value: return ''
    match = re.fullmatch(r'data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)', value)
    if not match or len(value) > 15_000_000: raise ValueError('Image must be a bounded, trusted raster data URI')
    base64.b64decode(match[2], validate=True)
    return value

def render(template_id, fmt, brief, output):
    spec = TEMPLATES[template_id]
    if fmt not in spec['formats']: raise ValueError('Unsupported format')
    ctx = dict(brief, format=fmt)
    for key in spec['required_fields'] + ['brand_name','brand_initial','language','category','kicker','source_label','footer_text']:
        if not ctx.get(key): raise ValueError(f'Missing field: {key}')
    for key in COLORS:
        if not re.fullmatch(r'#[0-9a-fA-F]{6}',ctx.get(key,'')): raise ValueError(f'Invalid color: {key}')
    if ctx['language'] not in ('en','ne'): raise ValueError('Unsupported language')
    if not re.fullmatch(r'(?:100|[0-9]{1,2})% (?:100|[0-9]{1,2})%',ctx.get('image_focus','50% 50%')): raise ValueError('Invalid image focus')
    ctx.setdefault('image_focus','50% 50%')
    for field in ('image_url','logo_url'): ctx[field] = image_data_uri(ctx.get(field,''))
    if len(ctx.get('headline','')) > 150: raise ValueError('Headline exceeds review budget')
    if len(ctx.get('summary','')) > 300: raise ValueError('Summary exceeds review budget')
    if 'items' in spec['required_fields']:
        items=ctx['items']; limits={'comparison':(2,2),'daily-mcq':(4,4),'bar-chart':(2,4)}
        lo,hi=limits.get(template_id,(1,4))
        if not isinstance(items,list) or not lo<=len(items)<=hi: raise ValueError('Wrong item count')
        if template_id=='bar-chart':
            for item in items:
                if type(item.get('percent')) not in (int,float) or not 0<=item['percent']<=100: raise ValueError('Invalid bar percent')
    template=Engine(autoescape=True).from_string((ROOT/spec['html']).read_text())
    rendered=template.render(Context(ctx,autoescape=True))
    w,h=REGISTRY['formats'][fmt]
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        try:
            page=browser.new_page(viewport={'width':w,'height':h},device_scale_factor=1,java_script_enabled=True)
            page.route('**/*', lambda route: route.abort()) # block network access, not inline data
            page.set_content(rendered,wait_until='load')
            page.evaluate('document.fonts.ready')
            errors=page.evaluate('''() => {const bad=[]; for(const im of document.images)if(!im.complete||!im.naturalWidth)bad.push('broken image');const f=document.querySelector('.footer').getBoundingClientRect();for(const e of document.querySelectorAll('.content,.panel,.photo-copy,.split-copy')){const r=e.getBoundingClientRect();for(const c of e.children){const q=c.getBoundingClientRect();if(q.top<r.top-2||q.bottom>Math.min(r.bottom,f.top)+2||q.left<r.left-2||q.right>r.right+2||c.scrollWidth>c.clientWidth+2)bad.push('overflow: '+c.tagName)}}return bad}''')
            if errors: raise ValueError('Manual layout review: '+', '.join(errors))
            page.screenshot(path=str(output),animations='disabled')
        finally: browser.close()
