import math
L=[1.00,0.62,0.86,0.50,0.95,0.68,0.80,0.46,0.92,0.58,0.76,0.54]     # like voice levels
def burst(cx,cy,R,color,center):
    r0,maxL,w=R*0.10,R*0.50,R*0.125
    out=[]
    for i,f in enumerate(L):
        a=-math.pi/2+2*math.pi*i/len(L)+0.06
        x1,y1=cx+r0*math.cos(a),cy+r0*math.sin(a); x2,y2=cx+(r0+maxL*f)*math.cos(a),cy+(r0+maxL*f)*math.sin(a)
        out.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" stroke-width="{w:.1f}" stroke-linecap="round"/>')
    out.append(f'<circle cx="{cx}" cy="{cy}" r="{R*0.13:.1f}" fill="{center}"/>')
    return "\n".join(out)
def pt(cx,cy,R,deg): a=math.radians(deg); return cx+R*math.cos(a),cy+R*math.sin(a)
def bubble(cx,cy,R):
    a=pt(cx,cy,R,118); b=pt(cx,cy,R,152)
    tip=(cx-R*0.98,cy+R*0.98)
    c1=(cx-R*0.62,cy+R*0.98); c2=(cx-R*0.95,cy+R*0.70)
    return (f'<circle cx="{cx}" cy="{cy}" r="{R}"/>'
            f'<path d="M{a[0]:.1f} {a[1]:.1f} Q {c1[0]:.1f} {c1[1]:.1f} {tip[0]:.1f} {tip[1]:.1f} Q {c2[0]:.1f} {c2[1]:.1f} {b[0]:.1f} {b[1]:.1f} Z"/>')
def svg(text):
    cx,cy,R=(262,200,142) if text else (268,240,180)
    s=f'''<svg width="512" height="512" viewBox="0 0 512 512" xmlns="http://www.w3.org/2000/svg">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#e3876a"/><stop offset="1" stop-color="#bf5639"/></linearGradient>
<filter id="s" x="-30%" y="-30%" width="160%" height="170%"><feDropShadow dx="0" dy="10" stdDeviation="14" flood-color="#6e2615" flood-opacity=".33"/></filter></defs>
<rect width="512" height="512" fill="url(#g)"/>
<g filter="url(#s)" fill="#faf6ee">{bubble(cx,cy,R)}</g>
{burst(cx,cy,R,"#d36a43","#d36a43")}'''
    if text:
        s+='<text x="256" y="455" text-anchor="middle" font-family="Georgia, serif" font-size="66" fill="#faf6ee" letter-spacing="-1">Hey Claude</text>'
    return s+"</svg>"
if __name__=="__main__":
  for name,t in(("icon",False),("icon-text",True)):
      open(name+".html","w",encoding="utf-8").write('<!doctype html><html><head><meta charset="utf-8"><style>*{margin:0}body{width:512px;height:512px;overflow:hidden}</style></head><body>'+svg(t)+'</body></html>')
