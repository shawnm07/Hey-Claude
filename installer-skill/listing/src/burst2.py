import math, mk
# organic, hand-drawn rays: narrow at the center, wider toward rounded tips, uneven angles and lengths
RAYS=[(0,1.00),(29,0.70),(61,0.90),(88,0.62),(121,0.96),(148,0.66),(181,0.86),(207,0.58),(240,0.98),(268,0.64),(299,0.84),(331,0.60)]
def ray(cx,cy,deg,length,w0,w1):
    a=math.radians(deg-90); ux,uy=math.cos(a),math.sin(a); px,py=-uy,ux
    bx,by=cx+ux*2,cy+uy*2; tx,ty=cx+ux*length,cy+uy*length
    p=lambda x,y,w,s:(x+px*w*s,y+py*w*s)
    b1,b2=p(bx,by,w0/2,1),p(bx,by,w0/2,-1); t1,t2=p(tx,ty,w1/2,1),p(tx,ty,w1/2,-1)
    r=w1/2
    return (f'<path d="M{b1[0]:.1f} {b1[1]:.1f} L{t1[0]:.1f} {t1[1]:.1f} A{r:.1f} {r:.1f} 0 0 0 {t2[0]:.1f} {t2[1]:.1f} '
            f'L{b2[0]:.1f} {b2[1]:.1f} Z"/>')
def burst(cx,cy,R,color):
    maxL=R*0.66
    return f'<g fill="{color}">'+"".join(ray(cx,cy,d,maxL*f,R*0.05,R*0.13) for d,f in RAYS)+f'<circle cx="{cx}" cy="{cy}" r="{R*0.07:.1f}"/></g>'
mk.burst=lambda cx,cy,R,color,center: burst(cx,cy,R,color)
for name,t in(("icon",False),("icon-text",True)):
    open(name+".html","w",encoding="utf-8").write('<!doctype html><html><head><meta charset="utf-8"><style>*{margin:0}body{width:512px;height:512px;overflow:hidden}</style></head><body>'+mk.svg(t)+'</body></html>')
