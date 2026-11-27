from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
controller=(ROOT/'apps/web/src/features/v012/v012ExperienceController.ts').read_text('utf-8')
workspace=(ROOT/'apps/web/src/features/v012/V012Workspace.tsx').read_text('utf-8')
css=(ROOT/'apps/web/src/features/v012/v012Experience.css').read_text('utf-8')
errors=[]
checks={
 '10 second idle':'const IDLE_RETURN_MS = 10_000',
 'blank click cancel':'cancelSelection();',
 'escape showcase':"enterShowcase('escape')",
 'idle showcase':"enterShowcase('idle')",
 'manual showcase':"enterShowcase('manual')",
 'showcase button':'全屏展示',
 'showcase class':"host.classList.add('is-showcase-mode')",
 'motion resume':'ensureMotionRunning()',
}
for label,needle in checks.items():
    if needle not in controller: errors.append(f'missing behavior: {label}')
if "import './v012Experience.css'" not in workspace: errors.append('experience css not mounted')
if 'installV012ExperienceController' not in workspace: errors.append('experience controller not mounted')
if '.v012-react-host.is-showcase-mode' not in css: errors.append('showcase CSS missing')
if errors:
    print('\n'.join('ERROR: '+e for e in errors));sys.exit(1)
print('Experience V1.1 interaction invariants ok')
