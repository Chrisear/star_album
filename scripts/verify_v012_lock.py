from pathlib import Path
from bs4 import BeautifulSoup
from argparse import ArgumentParser
import json,re,sys
parser = ArgumentParser(description='Verify an unmodified V0.12 source package against its reference UI.')
parser.add_argument('--baseline-dir', type=Path, default=Path(__file__).resolve().parents[1])
ROOT = parser.parse_args().baseline_dir.resolve()
ref=ROOT/'reference/ui-v0.12/core_engine_demo_v0.12.html'
html=ref.read_text('utf-8',errors='ignore')
soup=BeautifulSoup(html,'html.parser')
errors=[]

# 1) CSS must remain exact.
ref_css='\n'.join(x.get_text() for x in soup.find_all('style'))
css=(ROOT/'apps/web/src/features/v012/v012.css').read_text('utf-8')
if css!=ref_css: errors.append('V0.12 CSS differs from locked reference')

# 2) Runtime logic must remain exact apart from TS/module glue.
ref_script='\n'.join(x.get_text() for x in soup.find_all('script'))
ref_lines=ref_script.splitlines()
if not ref_lines or not ref_lines[0].startswith('window.DEMO_PHOTOS='):
    errors.append('reference demo catalog line not found')
else:
    ref_runtime='\n'.join(ref_lines[1:]).strip()
    runtime=(ROOT/'apps/web/src/features/v012/v012Runtime.ts').read_text('utf-8')
    runtime=runtime.replace('// @ts-nocheck\n','',1)
    runtime=runtime.replace('/* Exact V0.12 scene/runtime migrated from the locked baseline. Do not visually change without a new UI lock version. */\n','',1)
    runtime=runtime.replace('\n\nconst EngineScene = window.EngineScene;\n\n','\n\n',1)
    runtime=runtime.replace('\nexport {};\n','\n').strip()
    if runtime!=ref_runtime: errors.append('V0.12 runtime logic differs from locked reference beyond module glue')

# 3) Demo catalog must remain data-equivalent.
if ref_lines:
    ref_photos=json.loads(ref_lines[0][len('window.DEMO_PHOTOS='):-1])
    photo_ts=(ROOT/'apps/web/src/features/v012/demoPhotos.ts').read_text('utf-8')
    m=re.search(r'export const DEMO_PHOTOS: V012DemoPhoto\[\] = (\[.*\]) as V012DemoPhoto\[\];',photo_ts,re.S)
    if not m: errors.append('migrated demo catalog not found')
    elif json.loads(m.group(1))!=ref_photos: errors.append('migrated demo catalog differs from V0.12')

# 4) Explicit product invariants, for readable failure messages.
runtime_full=(ROOT/'apps/web/src/features/v012/v012Runtime.ts').read_text('utf-8')
checks={
 'photo density 2x':'this.density={photos:2,purple:3}',
 'outer speed half':'this.outerRotationSpeed=.5',
 'purple signal speed 3x':'this.signalSpeed=3',
 'rest heart 72':'this.heartRestBpm = 72',
 'selected heart 1.5x':'this.heartRestBpm*(this.selectedId?1.5:1)',
 'torus geometry':'this.torus = {majorRadius:2.72,tubeRadius:1.02}',
 'selected max photo':'const maximized=photo.id===this.selectedId',
 'persistent selected link':'link.persistent=true',
}
for label,needle in checks.items():
    if needle not in runtime_full: errors.append(f'missing lock invariant: {label}')

if errors:
    print('\n'.join('ERROR: '+e for e in errors)); sys.exit(1)
print('V0.12 exact CSS/runtime/catalog parity + lock invariants ok')
