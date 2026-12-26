import json,sys,re,unicodedata
def A(x): return ''.join(c for c in unicodedata.normalize('NFKD',str(x)) if not unicodedata.combining(c)).replace('ı','i').replace('ł','l').replace('ø','o').replace('ß','ss')
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,KeepTogether
src,out,title,intro=sys.argv[1:5]
res=json.load(open(src))
GREEN=colors.HexColor("#1f7a3a");DARK=colors.HexColor("#1b1f24");GREY=colors.HexColor("#f2f4f6")
H1=ParagraphStyle("h1",fontName="Helvetica-Bold",fontSize=16,leading=20,textColor=DARK,spaceAfter=3)
H2=ParagraphStyle("h2",fontName="Helvetica-Bold",fontSize=11.5,leading=14,textColor=GREEN,spaceBefore=6,spaceAfter=3)
P=ParagraphStyle("p",fontName="Helvetica",fontSize=8.8,leading=11.5,textColor=DARK)
SM=ParagraphStyle("s",fontName="Helvetica",fontSize=7.8,leading=9.8,textColor=colors.HexColor("#555"))
C=ParagraphStyle("c",fontName="Helvetica",fontSize=7.9,leading=9.6,textColor=DARK)
CB=ParagraphStyle("cb",parent=C,fontName="Helvetica-Bold");HD=ParagraphStyle("hd",parent=CB,textColor=colors.white)
def tbl(h,rows,w):
    d=[[Paragraph(x,HD) for x in h]]+[[Paragraph(A(c),CB if i==0 else C) for i,c in enumerate(r)] for r in rows]
    t=Table(d,colWidths=w,repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),GREEN),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,GREY]),("VALIGN",(0,0),(-1,-1),"TOP"),
      ("GRID",(0,0),(-1,-1),0.25,colors.HexColor("#d0d5da")),("TOPPADDING",(0,0),(-1,-1),1.8),("BOTTOMPADDING",(0,0),(-1,-1),1.8)]));return t
f=lambda r:(f"{r[0]}/{r[1]}",f"{r[2]}/{r[3]}",f"{r[4]}/{r[5]}")
FAV_SCORE_MIN=1.55
def keep(p):
    lab=p[0]
    if lab.startswith('M|'):
        l=lab[2:]
        return not(l in('Over 1.5 goals','Under 4.5 goals') or l.startswith('Under 12.5') or l.startswith('Under 11.5'))
    if lab.startswith('P|'): return True
    m=re.search(r'avg ([\d.]+) goals',p[3])
    if lab.endswith(' to score') and m and float(m.group(1))>FAV_SCORE_MIN: return False
    m=re.search(r' (\d)\+ shots on target',lab); a=re.search(r'avg ([\d.]+);',p[3])
    if m and a and int(m.group(1))<=3 and float(a.group(1))>=5: return False
    return True
short=lambda n:n.replace('Manchester City','Man City').replace('Manchester United','Man Utd').replace('AFC ','').replace(' United','').replace(' City','').replace('Wolverhampton Wanderers','Wolves').replace('Hamburger SV','Hamburg').replace('Borussia ','').replace('Eintracht ','').replace('Bayer ','').replace('Queens Park Rangers','QPR').replace('Tottenham Hotspur','Spurs').replace('Blackburn Rovers','Blackburn').replace('1. FC ','').replace(' 05','')
def nm(s):
    for full in sorted(set(sum([[g['home'],g['away']] for g in res],[])),key=len,reverse=True): s=s.replace(full,short(full))
    return s
best=[];alt=[];story=[Paragraph(title,H1),Paragraph(intro,P)];blocks=[]
for g in res:
    gm=f"{short(g['home'])} v {short(g['away'])}"; team,pl=[],[]
    for p in g['picks']:
        if not keep(p): continue
        if p[0].startswith('M|'):
            rH,rA,t=p[1],p[2],p[3]
            row=[p[0][2:],f"{short(g['home'])} {f(rH)[0]}<br/>{short(g['away'])} {f(rA)[0]}",f"{f(rH)[1]} / {f(rA)[1]}",f"{f(rH)[2]} / {f(rA)[2]}",t+": both teams' games"]
            team.append(row)
            if t=='Safer': best.append(((rH[0]/rH[1]+rA[0]/rA[1])/2,[p[0][2:],gm]+row[1:4]+["Both teams' games"]))
        elif p[0].startswith('P|'):
            pl.append([nm(p[0][2:])]+list(f(p[1]))+[p[2]+": "+p[3]+" (starts)"])
            alt.append(((p[1][0]/p[1][1]+p[1][4]/p[1][5]/2)-(0 if p[2]=='Safer' else 0.3),[nm(p[0][2:]),gm]+list(f(p[1]))+[p[2]+": "+p[3]+" (starts)"]))
        else:
            team.append([nm(p[0])]+list(f(p[1]))+[p[2]+": "+nm(p[3])])
            if p[2]=='Safer': best.append((p[1][0]/p[1][1]+p[1][4]/p[1][5]/2,[nm(p[0]),gm]+list(f(p[1]))+[nm(p[3])]))
            else: alt.append((p[1][0]/p[1][1]+p[1][4]/p[1][5]/2-0.3,[nm(p[0]),gm]+list(f(p[1]))+["Riskier: "+nm(p[3])]))
    b=[Paragraph(f"{gm} - {g['utc'][11:16]} ({g['league'].split(' (')[0]})",H2)]
    if team: b.append(tbl(["Team / match bet","Season","Last 10","Last 5","Why"],team,[150,90,62,62,179]))
    if pl: b+=[Spacer(1,2),tbl(["Player bet","Season","Last 10","Last 5","Why"],pl,[150,50,50,50,243])]
    if not team and not pl: b.append(Paragraph("Nothing clears the bar.",SM))
    blocks.append(KeepTogether(b))
best.sort(key=lambda x:-x[0])
if len(best)<8: alt.sort(key=lambda x:-x[0]); best+=alt[:8-len(best)]
story+=[Paragraph("Best picks across the block",H2),tbl(["Bet","Game","Season","Last 10","Last 5","Why"],[b for _,b in best[:16]],[128,92,78,52,52,141])]
story+=blocks
story+=[Spacer(1,5),Paragraph("<b>How to read:</b> Safer = 80%+ this season and 4+ of the last 5. Riskier = 50-79% this season, 7+ of the last 10 and 4+ of the last 5. Match bets need both teams' games to clear. Player records use starts only. Lines too short to be worth betting (big favourites to score, over 1.5 goals, under 4.5 goals) are left out. <b>Check line-ups an hour before kick-off.</b>",SM)]
SimpleDocTemplate(out,pagesize=A4,leftMargin=22,rightMargin=22,topMargin=20,bottomMargin=16,title=title).build(story)
print("ok")
