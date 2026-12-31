from __future__ import annotations
import json, math, os, re, requests
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup

def _norm_pdf(x):
 try:return math.exp(-0.5*x*x)/math.sqrt(2*math.pi)
 except Exception:return None

def _vanna_proxy(spot,strike,iv,t):
 """Black-Scholes vanna proxy: dDelta/dVol. Not dealer positioning."""
 try:
  if not spot or not strike or not iv or not t:return None
  sig=float(iv); 
  if sig>3:sig/=100.0
  if sig<=0:return None
  sq=math.sqrt(max(t,1e-9))
  d1=(math.log(spot/strike)+0.5*sig*sig*t)/(sig*sq)
  d2=d1-sig*sq
  return _norm_pdf(d1)*(-d2/sig)
 except Exception:return None

def _max_pain(calls,puts):
 """Strike with the lowest aggregate holder payoff; O(n log n), suitable for full Cboe chains."""
 call_oi={};put_oi={}
 for x in calls:
  k=float(x.get("strike") or 0);oi=float(x.get("openInterest") or 0)
  if k>0 and oi>0:call_oi[k]=call_oi.get(k,0.0)+oi
 for x in puts:
  k=float(x.get("strike") or 0);oi=float(x.get("openInterest") or 0)
  if k>0 and oi>0:put_oi[k]=put_oi.get(k,0.0)+oi
 strikes=sorted(set(call_oi)|set(put_oi))
 if not strikes:return None
 n=len(strikes);call_prefix_oi=[0.0]*n;call_prefix_koi=[0.0]*n
 put_suffix_oi=[0.0]*n;put_suffix_koi=[0.0]*n
 for i,k in enumerate(strikes):
  oi=call_oi.get(k,0.0)
  call_prefix_oi[i]=(call_prefix_oi[i-1] if i else 0.0)+oi
  call_prefix_koi[i]=(call_prefix_koi[i-1] if i else 0.0)+k*oi
 for i in range(n-1,-1,-1):
  k=strikes[i];oi=put_oi.get(k,0.0)
  put_suffix_oi[i]=(put_suffix_oi[i+1] if i+1<n else 0.0)+oi
  put_suffix_koi[i]=(put_suffix_koi[i+1] if i+1<n else 0.0)+k*oi
 best_strike=None;best_loss=None
 for i,k in enumerate(strikes):
  lower_oi=call_prefix_oi[i-1] if i else 0.0
  lower_koi=call_prefix_koi[i-1] if i else 0.0
  upper_oi=put_suffix_oi[i+1] if i+1<n else 0.0
  upper_koi=put_suffix_koi[i+1] if i+1<n else 0.0
  loss=max(0.0,k*lower_oi-lower_koi)+max(0.0,upper_koi-k*upper_oi)
  if best_loss is None or loss<best_loss:
   best_strike=k;best_loss=loss
 return best_strike


def _option_gex(calls,puts,spot):
 scale=float(spot or 0)**2*0.01*100.0
 by_strike={}; posZones=[]; negZones=[]; callWall=None; putWall=None
 for x in calls:
  strike=float(x.get("strike") or 0)
  v=float(x.get("openInterest",0) or 0)*float(x.get("gamma",0) or 0)*scale
  by_strike[strike]=by_strike.get(strike,0.0)+v
  posZones.append({"strike":x.get("strike"),"gamma":v})
  if v>0 and (callWall is None or v>callWall["gamma"]): callWall={"strike":x.get("strike"),"gamma":v}
 for x in puts:
  strike=float(x.get("strike") or 0)
  v=-float(x.get("openInterest",0) or 0)*float(x.get("gamma",0) or 0)*scale
  by_strike[strike]=by_strike.get(strike,0.0)+v
  negZones.append({"strike":x.get("strike"),"gamma":v})
  if v<0 and (putWall is None or v<putWall["gamma"]): putWall={"strike":x.get("strike"),"gamma":v}
 vals=sorted(by_strike.items())
 net=sum(v for _,v in vals); pos=sum(v for _,v in vals if v>0); neg=sum(v for _,v in vals if v<0)
 # Public-chain gamma-flip proxy: the strike where cumulative signed GEX crosses zero.
 cum=0.0; prev_k=None; prev_cum=None; flip=None
 for k,v in vals:
  nxt=cum+v
  if prev_k is not None and ((cum<0 and nxt>=0) or (cum>0 and nxt<=0)):
   flip=prev_k+(0-cum)*(k-prev_k)/(nxt-cum) if nxt!=cum else k
   break
  prev_k,prev_cum=k,cum
  cum=nxt
 regime="NEGATIVE · potencial amplificación" if net<0 else "POSITIVE · potencial estabilización" if net>0 else "NEUTRAL"
 effect="Los hedges modelados pueden reforzar el movimiento" if net<0 else "Los hedges modelados pueden amortiguar el movimiento" if net>0 else "Sin sesgo de gamma agregado"
 return {
  "gammaPositive":pos,"gammaNegative":neg,"gammaNet":net,"gammaTotal":net,
  "gammaRegime":regime,"gammaEffect":effect,"gammaFlip":None,"zeroGamma":None,
  "cumulativeStrikeCrossing":flip,
  "gammaFlipStatus":"Unavailable: cumulative strike crossing is not a spot-price gamma root",
  "callWall":callWall.get("strike") if callWall else None,
  "putWall":putWall.get("strike") if putWall else None,
  "positiveZones":sorted(posZones,key=lambda x:x["gamma"],reverse=True)[:8],
  "negativeZones":sorted(negZones,key=lambda x:abs(x["gamma"]),reverse=True)[:8]
 }

def _option_atm_iv(calls, puts, spot):
 # A same-expiry estimate may use observed neighbouring strikes. A missing
 # wing is never extrapolated and this estimate does not replace contract IVs.
 if not spot or not math.isfinite(spot) or spot <= 0:
  return None, None, 0
 values=[]; methods=[]; near_count=0
 for side in (calls, puts):
  eligible=sorted((r['strike'],r['iv'],r.get('ivSource') or 'contract_iv') for r in side
   if isinstance(r.get('iv'),(int,float)) and 0<r['iv']<3 and .95<=r['strike']/spot<=1.05)
  nearby=[row for row in eligible if abs(row[0]/spot-1)<=.02]
  near_count+=len(nearby)
  if nearby:
   _, iv, source=min(nearby,key=lambda row:abs(row[0]-spot))
   values.append(iv);methods.append(source)
  elif eligible and eligible[0][0]<spot<eligible[-1][0]:
   lo=max(row for row in eligible if row[0]<spot)
   hi=min(row for row in eligible if row[0]>spot)
   weight=math.log(spot/lo[0])/math.log(hi[0]/lo[0])
   values.append(math.sqrt((1-weight)*lo[1]**2+weight*hi[1]**2))
   methods.append('estimated_strike_interpolation')
 return (sum(values)/len(values) if values else None,
         ' + '.join(dict.fromkeys(methods)) or None,near_count)


def _partial_gamma(profile, reason):
 # Partial totals must travel with the denominator and cannot substitute for
 # the published aggregate, its regime, its walls or a crossing.
 if profile.get('partialGamma') is None and profile.get('gammaNet') is not None:
  profile['partialGamma']={key:profile.get(key) for key in
   ('gammaNet','gammaPositive','gammaNegative','gammaOiCoveragePct')}
 if profile.get('partialGamma'):
  profile['partialGamma']['reason']=reason


def _option_summary(rows,spot,expiration,oi_prev=None,*,valuation_time=None,reprice=None):
 valuation_time=valuation_time or datetime.now(timezone.utc)
 calls=[x for x in rows if x.get("type")=="C"]; puts=[x for x in rows if x.get("type")=="P"]
 ex=max(0,(expiration-valuation_time).total_seconds()/86400.0)
 co=sum(float(x.get("openInterest",0) or 0) for x in calls); po=sum(float(x.get("openInterest",0) or 0) for x in puts)
 cv=sum(float(x.get("volume",0) or 0) for x in calls); pv=sum(float(x.get("volume",0) or 0) for x in puts)
 gamma_coverage=sum(x.get("gamma") is not None for x in rows)/len(rows) if rows else 0
 delta_coverage=sum(x.get("delta") is not None for x in rows)/len(rows) if rows else 0
 iv_coverage=sum((x.get("ivDataAvailable") if "ivDataAvailable" in x else (x.get("iv") is not None and float(x.get("iv") or 0)>0)) for x in rows)/len(rows) if rows else 0
 gp=_option_gex(calls,puts,spot)
 # Opt-in until the V7 preview has been validated; production calculations stay unchanged.
 model_enabled=reprice if reprice is not None else os.getenv('MACRO_V7')=='1'
 if model_enabled:
  from v7_quant import gamma_flip
  model_rows=[dict(x,iv=x.get('modelIv',x.get('iv')),yearsToExpiry=(x['expiration']-valuation_time).total_seconds()/31536000 if isinstance(x.get('expiration'),datetime) else ex/365.0) for x in rows]
  gp.update(gamma_flip(model_rows,spot,ex/365.0))
 total_oi=co+po
 gamma_oi=sum(float(x.get('openInterest') or 0) for x in rows if x.get('gamma') is not None and math.isfinite(float(x['gamma'])) and x.get('oiDataAvailable',True))
 gamma_oi_coverage=gamma_oi/total_oi if total_oi else 0
 above_oi=sum(float(x.get("openInterest",0) or 0) for x in rows if float(x.get("strike") or 0)>spot)
 below_oi=sum(float(x.get("openInterest",0) or 0) for x in rows if float(x.get("strike") or 0)<spot)
 at_oi=max(0,total_oi-above_oi-below_oi)
 atm_row=min(rows,key=lambda x:abs(x["strike"]-spot),default={})
 iv_atm,iv_atm_method,atm_iv_contracts=_option_atm_iv(calls,puts,spot)
 atm_delta=atm_row.get("delta");atm_gamma=atm_row.get("gamma");atm_vanna=atm_row.get("vanna");atm_charm=atm_row.get("charm")
 from expected_move import expected_move, atm_straddle
 expected=expected_move(spot,iv_atm,ex,365)["move"] if iv_atm and math.isfinite(iv_atm) and ex>0 and math.isfinite(spot) and spot>0 else None
 max_pain=_max_pain(calls,puts)
 dex=None;vanna=None;charm_vals=[];gex_by=[]
 for x in rows:
  oi=float(x.get("openInterest",0) or 0); delta=x.get("delta"); gamma=float(x.get("gamma",0) or 0)
  if delta is not None:dex=(dex or 0)+oi*float(delta)*spot*100.0
  iv=float(x.get("iv") or 0); k=float(x.get("strike") or 0)
  if x.get("vanna") is not None:vanna=(vanna or 0)+oi*float(x["vanna"])*100.0
  else:
   vp=_vanna_proxy(spot,k,iv,max(ex,0)/365.0)
   if vp is not None:vanna=(vanna or 0)+oi*vp*100.0
  if x.get("charm") is not None:charm_vals.append(oi*float(x["charm"])*100.0)
  sign=1 if x.get("type")=="C" else -1
  gex_by.append({"strike":x.get("strike"),"gex":sign*oi*gamma*(spot**2)*0.01*100.0 if x.get("gamma") is not None or (oi==0 and x.get("oiDataAvailable",True)) else None,"oi":oi,"volume":float(x.get("volume",0) or 0),"ivPct":iv*100 if 0<iv<3 else None,"type":x.get("type")})
 oi_delta=None;largest_oi_change=None
 if oi_prev:
  oi_delta=sum(float(x.get("openInterest",0) or 0)-float(oi_prev.get(x.get("key"),0) or 0) for x in rows)
  changes=[]
  for x in rows:
   k=x.get("key")
   if k in oi_prev:
    d=float(x.get("openInterest",0) or 0)-float(oi_prev.get(k,0) or 0);changes.append({"strike":x.get("strike"),"type":x.get("type"),"change":d})
  if changes:largest_oi_change=max(changes,key=lambda z:abs(z["change"]))
 charm=sum(charm_vals) if charm_vals else None
 calls25=[x for x in calls if x.get("delta") is not None and float(x.get("iv") or 0)>0]
 puts25=[x for x in puts if x.get("delta") is not None and float(x.get("iv") or 0)>0]
 c25=min(calls25,key=lambda x:abs(float(x.get("delta"))-0.25)) if calls25 else None
 p25=min(puts25,key=lambda x:abs(float(x.get("delta"))+0.25)) if puts25 else None
 iv25c=float(c25.get("iv")) if c25 else None;iv25p=float(p25.get("iv")) if p25 else None
 if iv25c and iv25c>3:iv25c/=100.0
 if iv25p and iv25p>3:iv25p/=100.0
 rr25=(iv25c-iv25p)*100 if iv25c is not None and iv25p is not None else None
 call_oi_wall=max((x for x in calls if float(x.get("openInterest",0) or 0)>0),key=lambda x:float(x["openInterest"]),default=None)
 put_oi_wall=max((x for x in puts if float(x.get("openInterest",0) or 0)>0),key=lambda x:float(x["openInterest"]),default=None)
 strike_map={}
 for z in gex_by:
  k=z.get("strike")
  if k is None:continue
  key=str(k); a=strike_map.setdefault(key,{"strike":k,"gex":0.0,"callOi":0.0,"putOi":0.0,"callVolume":0.0,"putVolume":0.0})
  a["gex"]=a["gex"]+float(z["gex"]) if a["gex"] is not None and z.get("gex") is not None else None
  if z.get('ivPct') is not None and z.get('type') in ('C','P'):
   a['callIvPct' if z['type']=='C' else 'putIvPct']=z['ivPct']
  if z.get("type")=="C":a["callOi"]+=float(z.get("oi") or 0);a["callVolume"]+=float(z.get("volume") or 0)
  else:a["putOi"]+=float(z.get("oi") or 0);a["putVolume"]+=float(z.get("volume") or 0)
 strike_map=sorted(strike_map.values(),key=lambda z:float(z["strike"]))
 strike_count=len(strike_map)
 if len(strike_map)>60:
  nearest=sorted(strike_map,key=lambda z:abs(float(z["strike"])-spot))
  largest=sorted(strike_map,key=lambda z:z["callOi"]+z["putOi"],reverse=True)[:20]
  selected={z["strike"]:z for z in largest}
  for z in nearest:
   if len(selected)>=60:break
   selected.setdefault(z["strike"],z)
  strike_map=sorted(selected.values(),key=lambda z:float(z["strike"]))
 # Never publish a synthetic zero when too few contracts have calculable Greeks.
 is_v7=bool(model_enabled)
 # Exposure is weighted by OI: contracts with zero OI contribute exactly zero.
 # Keep the original count-based legacy guard outside V7.
 if (is_v7 and gamma_oi_coverage<.90) or (not is_v7 and gamma_coverage<.65):
  if is_v7 and gamma_oi>0:
   gp['gammaOiCoveragePct']=round(gamma_oi_coverage*100,2)
   _partial_gamma(gp,'Menos del 90% del OI informado tiene gamma utilizable para el GEX agregado')
  for key in ("gammaPositive","gammaNegative","gammaNet","gammaTotal","callWall","putWall"):gp[key]=None
  if not is_v7 and not reprice:gp["gammaFlip"]=gp["zeroGamma"]=None
  gp["gammaRegime"]="UNAVAILABLE · insufficient gamma coverage";gp["gammaEffect"]="No se publica GEX agregado porque faltan demasiadas griegas verificables."
  gp["positiveZones"]=[];gp["negativeZones"]=[]
  if not gamma_oi:
   gex_by=[]
   for z in strike_map:z["gex"]=None
 if delta_coverage<0.65:dex=None
 if iv_coverage<0.5:vanna=None
 return {
  "expiration":expiration.date().isoformat(),"daysToExpiry":round(ex,2),
  "gammaOiCoveragePct":round(gamma_oi_coverage*100,2),"gammaCoveragePct":round(gamma_coverage*100,1),"deltaCoveragePct":round(delta_coverage*100,1),"ivCoveragePct":round(iv_coverage*100,1),
  "callOi":co,"putOi":po,"putCallOi":po/co if co else None,"callVolume":cv,"putVolume":pv,"putCallVolume":pv/cv if cv else None,"putCallVol":pv/cv if cv else None,"totalVolume":cv+pv,"totalOpenInterest":total_oi,
  "oiAboveSpot":above_oi,"oiBelowSpot":below_oi,"oiAtSpot":at_oi,"oiAbovePct":above_oi/total_oi*100 if total_oi else None,"oiBelowPct":below_oi/total_oi*100 if total_oi else None,
  "atmStraddle":atm_straddle(rows,spot),
  "ivAtmMethod":iv_atm_method,"atmIvContractsWithin2Pct":atm_iv_contracts,
  "ivAtm":iv_atm*100 if iv_atm else None,"atmDelta":atm_delta,"atmGamma":atm_gamma,"atmVega":(float(atm_row.get("vega")) if atm_row.get("vega") is not None else None),"atmCharm":atm_charm,"expectedMove":expected,"expectedMovePct":expected/spot*100 if expected and spot else None,
  "iv25dCall":iv25c*100 if iv25c else None,"iv25dPut":iv25p*100 if iv25p else None,"riskReversal25d":rr25,"skew25d":rr25,
  "call25dStrike":c25.get("strike") if c25 else None,"put25dStrike":p25.get("strike") if p25 else None,
  "maxPain":max_pain,"maxPainDistance":max_pain-spot if max_pain is not None else None,"maxPainDistancePct":(max_pain-spot)/spot*100 if max_pain is not None and spot else None,
  "callWallOi":call_oi_wall.get("strike") if call_oi_wall else None,"callWallOiValue":call_oi_wall.get("openInterest") if call_oi_wall else None,"callWallVolume":call_oi_wall.get("volume") if call_oi_wall else None,
  "putWallOi":put_oi_wall.get("strike") if put_oi_wall else None,"putWallOiValue":put_oi_wall.get("openInterest") if put_oi_wall else None,"putWallVolume":put_oi_wall.get("volume") if put_oi_wall else None,
  "dexProxy":dex,"vannaProxy":vanna,"charm":charm,"oiChange":oi_delta,"largestOiChange":largest_oi_change,
  **gp,"gammaFlipDistance":(gp.get("gammaFlip")-spot) if gp.get("gammaFlip") is not None else None,"gammaFlipDistancePct":(gp.get("gammaFlip")-spot)/spot*100 if gp.get("gammaFlip") is not None and spot else None,
  "topGexStrikes":sorted((z for z in gex_by if z["gex"] is not None),key=lambda z:abs(z["gex"]),reverse=True)[:16],
  "strikeMap":strike_map,
  "strikeMapTotalStrikes":strike_count,
  "strikeMapOiCoveragePct":round(sum(z["callOi"]+z["putOi"] for z in strike_map)/total_oi*100,2) if total_oi else None,
  "sourceWindow":"Public delayed chain · OI/volume/IV; Greeks calculated with Black-Scholes"
 }

def _norm_pdf(x): return math.exp(-0.5*x*x)/math.sqrt(2*math.pi)
def _norm_cdf(x): return 0.5*(1+math.erf(x/math.sqrt(2)))
def _bs_price(S,K,T,sigma,r,typ):
 if not S or not K or T<=0 or not sigma or sigma<=0:return None
 try:
  sq=math.sqrt(T);d1=(math.log(S/K)+(r+0.5*sigma*sigma)*T)/(sigma*sq);d2=d1-sigma*sq
  if typ=="C":return S*_norm_cdf(d1)-K*math.exp(-r*T)*_norm_cdf(d2)
  return K*math.exp(-r*T)*_norm_cdf(-d2)-S*_norm_cdf(-d1)
 except Exception:return None

def _implied_volatility(price,S,K,T,r,typ):
 """Solve implied volatility from a public bid/ask midpoint or last trade; return None when unidentifiable."""
 if price is None or S is None or K is None or T<=0:return None
 try:
  price=float(price);S=float(S);K=float(K)
  intrinsic=max(0.0,S-K) if typ=="C" else max(0.0,K-S)
  if not math.isfinite(price) or price<=intrinsic+1e-8:return None
  lo,hi=0.005,5.0
  cap=S if typ=="C" else K*math.exp(-r*T)
  if price>=cap:return None
  for _ in range(80):
   mid=(lo+hi)/2;val=_bs_price(S,K,T,mid,r,typ)
   if val is None:return None
   if val>price:hi=mid
   else:lo=mid
  vol=(lo+hi)/2
  return vol if 0.005<=vol<=5.0 else None
 except (TypeError,ValueError,OverflowError):return None

def _midpoint_model_iv(bid,ask,spot,strike,years,typ,rate=.04):
 """European spot-model equivalent IV from a two-sided midpoint, not observed IV.
 Require a bracket and residual check. No last trade, floor, or extrapolated IV.
 """
 if bid is None or ask is None or not (0<bid<=ask) or years<=0:return None
 midpoint=(bid+ask)/2
 lo,hi=.005,2.999
 lower=_bs_price(spot,strike,years,lo,rate,typ);upper=_bs_price(spot,strike,years,hi,rate,typ)
 if lower is None or upper is None or not lower<midpoint<upper:return None
 # The quote must have identifiable time value in the model; very deep ITM/OTM
 # options whose IV only changes price below a cent are not a usable inversion.
 for _ in range(60):
  mid=(lo+hi)/2
  if _bs_price(spot,strike,years,mid,rate,typ)>midpoint:hi=mid
  else:lo=mid
 vol=(lo+hi)/2
 fit=_bs_price(spot,strike,years,vol,rate,typ)
 vega_step=_bs_price(spot,strike,years,vol+.001,rate,typ)-fit
 return vol if abs(fit-midpoint)<.005 and vega_step>=.001 else None

def _bs_greeks(S,K,T,sigma,r,typ):
 if not S or not K or T<=0 or not sigma or sigma<=0:return (None,None,None,None)
 try:
  d1=(math.log(S/K)+(r+0.5*sigma*sigma)*T)/(sigma*math.sqrt(T)); d2=d1-sigma*math.sqrt(T)
  delta=_norm_cdf(d1) if typ=="C" else _norm_cdf(d1)-1
  gamma=_norm_pdf(d1)/(S*sigma*math.sqrt(T))
  # Approximate vanna/charm proxies; useful as directional exposure estimates, not dealer-book observations.
  vanna=-math.exp(-r*T)*_norm_pdf(d1)*d2/sigma
  charm=-(math.exp(-r*T)*_norm_pdf(d1)*(2*r*T-d2*sigma*math.sqrt(T))/(2*T*sigma*math.sqrt(T)))
  if typ=="P": charm=-charm
  return delta,gamma,vanna,charm
 except Exception:return (None,None,None,None)

_YAHOO_OPTIONS_SESSION = None
_YAHOO_OPTIONS_CRUMB = None
_OPTIONS_PROVIDER_ERRORS = []

def _yahoo_option_chain(sym,expiration=None):
 """Fetch Yahoo's public options chain using a cookie/crumb session; direct unauthenticated calls now often return 401."""
 global _YAHOO_OPTIONS_SESSION,_YAHOO_OPTIONS_CRUMB
 u="https://query1.finance.yahoo.com/v7/finance/options/"+requests.utils.quote(sym,safe="")
 params={"date":str(int(expiration))} if expiration else {}
 try:
  if _YAHOO_OPTIONS_SESSION is None or not _YAHOO_OPTIONS_CRUMB:
   session=requests.Session()
   session.headers.update({"User-Agent":"Mozilla/5.0"})
   # Yahoo commonly requires a cookie-backed crumb for its options endpoint.
   # This endpoint establishes Yahoo's anonymous A3 cookie (its body can be 404).
   # The quote HTML page alone does not reliably establish this session.
   session.get("https://fc.yahoo.com",timeout=T)
   crumb_response=session.get("https://query1.finance.yahoo.com/v1/test/getcrumb",timeout=T)
   crumb_response.raise_for_status()
   crumb=crumb_response.text.strip()
   if not crumb or len(crumb)>100 or any(c.isspace() for c in crumb) or '<' in crumb:
    raise ValueError("Yahoo Finance did not return a valid crumb")
   _YAHOO_OPTIONS_SESSION=session;_YAHOO_OPTIONS_CRUMB=crumb
  query=dict(params);query["crumb"]=_YAHOO_OPTIONS_CRUMB
  response=_YAHOO_OPTIONS_SESSION.get(u,params=query,timeout=T)
  if response.status_code in (401,403):
   # Refresh once in case the cookie/crumb pair expired during the workflow.
   _YAHOO_OPTIONS_SESSION.get("https://fc.yahoo.com",timeout=T)
   crumb_response=_YAHOO_OPTIONS_SESSION.get("https://query1.finance.yahoo.com/v1/test/getcrumb",timeout=T)
   crumb_response.raise_for_status()
   _YAHOO_OPTIONS_CRUMB=crumb_response.text.strip()
   query["crumb"]=_YAHOO_OPTIONS_CRUMB
   response=_YAHOO_OPTIONS_SESSION.get(u,params=query,timeout=T)
  response.raise_for_status()
  j=response.json().get("optionChain",{}).get("result",[])
  return j[0] if j else None
 except Exception as e:
  msg="Yahoo options "+sym+": "+type(e).__name__+" (cookie/crumb)"
  if msg not in _OPTIONS_PROVIDER_ERRORS:_OPTIONS_PROVIDER_ERRORS.append(msg)
  print("YAHOO OPTIONS AUTH",sym,type(e).__name__)  # Request URLs may contain the crumb.
  # Preserve the old direct route as a final fallback for environments where Yahoo does not require a crumb.
  try:
   j=get(u,params).json().get("optionChain",{}).get("result",[])
   return j[0] if j else None
  except Exception as direct:
   msg="Yahoo options "+sym+": "+type(direct).__name__+" (direct)"
   if msg not in _OPTIONS_PROVIDER_ERRORS:_OPTIONS_PROVIDER_ERRORS.append(msg)
   print("YAHOO OPTIONS DIRECT",sym,type(direct).__name__,str(direct)[:120])
   return None

_MASSIVE_PAUSE = False


def _massive_json(path, params=None):
 from urllib.parse import urlparse
 global _MASSIVE_PAUSE
 key=os.getenv("MASSIVE_API_KEY")
 if not key or _MASSIVE_PAUSE:return None
 url="https://api.massive.com"+path if path.startswith("/") else path
 target=urlparse(url)
 if target.scheme!="https" or target.netloc!="api.massive.com" or not target.path.startswith("/v3/snapshot/options/"):
  return None
 try:
  r=requests.get(url,params={**(params or {}),"apiKey":key},
                 headers={"Accept":"application/json","User-Agent":"MacroTerminal/6.0"},
                 timeout=T,allow_redirects=False)
  if r.status_code!=200:
   if r.status_code in (401,403,429):_MASSIVE_PAUSE=True
   error="Massive · HTTP "+str(r.status_code)
   if error not in _OPTIONS_PROVIDER_ERRORS:_OPTIONS_PROVIDER_ERRORS.append(error)
   return None
  return r.json()
 except (requests.RequestException,ValueError) as exc:
  # Do not log request URLs: Massive authentication is in the query.
  msg="Massive · "+type(exc).__name__
  if msg not in _OPTIONS_PROVIDER_ERRORS:_OPTIONS_PROVIDER_ERRORS.append(msg)
  return None


def _massive_follow_pages(j,max_pages=5):
 rows=list(j.get("results") or [])
 nxt=j.get("next_url");pages=1
 while nxt and pages<max_pages:
  reply=_massive_json(nxt)
  if not reply:break
  rows.extend(reply.get("results") or [])
  nxt=reply.get("next_url");pages+=1
 j["paginationComplete"]=not nxt
 return rows


def _option_root(symbol):
 return re.sub(r'\d{6}[CP]\d{8}$','',str(symbol or '').removeprefix('O:'))


def _option_expiration_bounds(ex,root,clock):
 day=datetime.fromisoformat(ex).date()
 am=root in ("SPX","SPXO","NDX","RUT","DJX")
 expiry=datetime(day.year,day.month,day.day,9 if am else 16,30 if am else 0,
                 tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)
 return expiry,(expiry-clock).total_seconds()/31536000,am


def _option_observed_fields(profile, rows):
 """A missing field is distinct from a reported zero."""
 for name,available,keys in (
  ("openInterest","oiDataAvailable",("callOi","putOi","totalOpenInterest","putCallOi")),
  ("volume","volumeDataAvailable",("callVolume","putVolume","totalVolume","putCallVolume","putCallVol")),
 ):
  observed=[row for row in rows if row.get(available,True)]
  profile["chainQuality"][name+"ReportedContracts"]=len(observed)
  if len(observed)<len(rows):
   for side,key in zip(('C','P'),keys):
    if not any(row.get('type')==side for row in observed):
     profile[key]=None
   profile[keys[2]]=profile[keys[3]]=None
   if name=='volume':profile['putCallVol']=None
  for strike in profile.get("strikeMap",[]):
   contracts=[r for r in rows if r["strike"]==strike["strike"]]
   for side,prefix in (("C","call"),("P","put")):
    if any(r["type"]==side for r in contracts) and not any(
       r["type"]==side and r.get(available,True) for r in contracts):
     strike[prefix+("Oi" if name=="openInterest" else "Volume")]=None


def _massive_option_chain(underlying):
 try:
  if not os.getenv("MASSIVE_API_KEY"):return None
  clock=datetime.now(timezone.utc)
  today=clock.astimezone(ZoneInfo("America/New_York")).date()
  path="/v3/snapshot/options/"+requests.utils.quote(("I:" if underlying in {"SPX","NDX","DJX","RUT","VIX"} else "")+underlying,safe="")
  base=_massive_json(path,{"expiration_date.gte":today.isoformat(),"limit":"250"})
  if not base:return None
  base_rows=_massive_follow_pages(base)
  if not base_rows:return None
  spot=None
  for x in base_rows:
   spot=num((x.get("underlying_asset") or {}).get("price") or x.get("underlying_price"))
   if spot is not None:break
  if spot is None or spot<=0:return None
  if str(underlying).upper()=="DJX" and spot>3000:
   spot=spot/100.0  # Avoid mixing DJIA index level with DJX 1/100-scale strikes.
  exps=sorted({str((x.get("details") or {}).get("expiration_date") or x.get("expiration_date") or "")[:10] for x in base_rows if (x.get("details") or {}).get("expiration_date") or x.get("expiration_date")})
  exps=[x for x in exps if x]
  if not exps:return None
  candidates=[]
  for ex in exps:
   try:
    d=datetime.fromisoformat(ex).date();days=(d-today).days
    if days>=0:candidates.append((d,ex,days))
   except Exception:pass
  if not candidates:return None
  selected=[]
  for bucket,predicate in (
   ("0DTE",lambda d:d==0),("NEXT",lambda d:0<d<=7),("7-30D",lambda d:7<d<=30),("30-90D",lambda d:30<d<=90)):
   c=[z for z in candidates if predicate(z[2])]
   if c:selected.append((bucket,c[0]))
  if not selected:selected=[("NEXT",candidates[0])]
  profiles=[]
  for bucket,(_,ex,_) in selected[:4]:
   j=_massive_json(path,{"expiration_date":ex,"limit":"250"})
   j=j or {}
   rows=_massive_follow_pages(j)
   classes={}
   for x in rows:
    det=x.get("details") or {};day=x.get("day") or {};greeks=x.get("greeks") or {}
    typ=str(det.get("contract_type") or x.get("contract_type") or "").lower()
    if typ not in ("call","put"):continue
    strike=num(det.get("strike_price") or x.get("strike_price"))
    if strike is None:continue
    typ_code="C" if typ=="call" else "P"
    oi_raw=num(x.get("open_interest"));vol_raw=num(day.get("volume") if day.get("volume") is not None else x.get("volume"))
    bid=num((x.get("last_quote") or {}).get("bid"));ask=num((x.get("last_quote") or {}).get("ask"));last_price=num((x.get("last_trade") or {}).get("price"))
    iv_provider_raw=num(x.get("implied_volatility") if x.get("implied_volatility") is not None else greeks.get("iv"))
    iv_provider_available=iv_provider_raw is not None and 0.0001<iv_provider_raw<3
    iv_raw=iv_provider_raw
    symbol=det.get("ticker") or x.get("ticker")
    root=_option_root(symbol)
    roots={"SPX":{"SPX","SPXW","SPXO"},"NDX":{"NDX","NDXP"},"DJX":{"DJX","DJXW"},
           "VIX":{"VIX","VIXW"},"RUT":{"RUT","RUTW"}}
    if root not in roots.get(underlying,{underlying}) or num(det.get("shares_per_contract")) not in (100,None):continue
    exp_at,T_years,am=_option_expiration_bounds(ex,root,clock)
    if T_years<=0:continue
    model_ok=ex>today.isoformat() and not am and underlying!="VIX"
    if iv_raw is not None and not 0.0001<iv_raw<3:iv_raw=None
    if iv_raw is None and model_ok:iv_raw=_midpoint_model_iv(bid,ask,spot,strike,T_years,typ_code)
    iv=iv_raw if iv_raw is not None and iv_raw>0 else None
    delta=num(greeks.get("delta"));gamma=num(greeks.get("gamma"));vanna=num(greeks.get("vanna"));charm=num(greeks.get("charm"));vega=num(greeks.get("vega"))
    greeks_provider_available=all(v is not None for v in (delta,gamma,vega))
    if iv is not None and model_ok and (delta is None or gamma is None or vanna is None or charm is None):
     calc_delta,calc_gamma,calc_vanna,calc_charm=_bs_greeks(float(spot),strike,T_years,iv if iv<3 else iv/100,0.04,typ_code)
     if delta is None:delta=calc_delta
     if gamma is None:gamma=calc_gamma
     if vanna is None:vanna=calc_vanna
     if charm is None:charm=calc_charm
    if iv is not None and vega is None and model_ok:
     sigma=iv if iv<3 else iv/100
     try:
      d1=(math.log(float(spot)/strike)+(0.04+0.5*sigma*sigma)*T_years)/(sigma*math.sqrt(T_years))
      vega=_norm_pdf(d1)*float(spot)*math.sqrt(T_years)
     except Exception:vega=None
    classes.setdefault(root,[]).append({"strike":strike,"openInterest":oi_raw if oi_raw is not None else 0,"oiDataAvailable":oi_raw is not None,
     "volume":vol_raw if vol_raw is not None else 0,"volumeDataAvailable":vol_raw is not None,"iv":iv if iv is not None else 0,"ivDataAvailable":iv is not None,
     "ivProviderAvailable":iv_provider_available,"greeksProviderAvailable":greeks_provider_available,
     "greeksAvailable":all(v is not None for v in (delta,gamma,vega)),
     "delta":delta,"gamma":gamma,"vanna":vanna,"charm":charm,"vega":vega,"type":typ_code,"expiration":ex,
     "bid":bid,"ask":ask,"lastPrice":last_price,"contractSymbol":symbol})
   for root,mapped in classes.items():
    exp_at,_,am=_option_expiration_bounds(ex,root,clock)
    oi_coverage=sum(row["oiDataAvailable"] for row in mapped)/len(mapped)
    p=_option_summary(mapped,float(spot),exp_at)
    iv_coverage=sum(row["ivDataAvailable"] for row in mapped)/len(mapped)
    iv_provider_coverage=sum(row["ivProviderAvailable"] for row in mapped)/len(mapped)
    greeks_provider_coverage=sum(row["greeksProviderAvailable"] for row in mapped)/len(mapped)
    greeks_coverage=sum(row["greeksAvailable"] for row in mapped)/len(mapped)
    p.update(bucket=bucket,contractCode=root,expirationAt=exp_at.isoformat(),
     expirationPrecision="assumed_standard_close",observedAt=None,source="Massive Options Snapshot",
     dataStatus="SNAPSHOT · retraso del plan no confirmado",
     chainCount=len(mapped),oiCoveragePct=round(oi_coverage*100,1),ivCoveragePct=round(iv_coverage*100,1),
     providerIvCoveragePct=round(iv_provider_coverage*100,1),
     providerGreeksCoveragePct=round(greeks_provider_coverage*100,1),greeksCoveragePct=round(greeks_coverage*100,1),
     modelScope="Muestra Massive · clase de contrato separada; cobertura de mercado no acreditada",
     gexCurrency="USD",gexUnit="USD per 1% underlying move",
     chainQuality={"receivedContracts":len(mapped),"distinctStrikes":len({r["strike"] for r in mapped}),
       "validBidAskContracts":sum(r["bid"] is not None and r["ask"] is not None and 0<r["bid"]<=r["ask"] for r in mapped),
       "validProviderIvContracts":sum(r["ivProviderAvailable"] for r in mapped),
       "partialPage":not j["paginationComplete"],"unknownMarketCoverage":True})
    _option_observed_fields(p,mapped)
    # Repriced Flip needs validated intraday/forward assumptions. Exposure
    # using provider gamma is independent, except for incomplete OI.
    if am or underlying=="VIX" or bucket=="0DTE":
     for key in ("gammaFlip","zeroGamma","gammaFlipModel","gammaScenario","gammaFlipSensitivity","gammaFlipRoots"):
      p.pop(key,None)
     p["gammaFlipStatus"]="La hora o el forward contractual exige un modelo específico"
     if am or underlying=="VIX" or bucket=="0DTE":
      p['expectedRangeUnavailable']='Plazo contractual o forward sin confirmar'
      p["expectedMove"]=p["expectedMovePct"]=None
    if oi_coverage<1 or not p.get("totalOpenInterest") or not j["paginationComplete"]:
     if any(q.get('oiDataAvailable') and q.get('openInterest',0)>0 for q in mapped):
      _partial_gamma(p,'Paginación incompleta o interés abierto incompleto en la muestra Massive')
     for key in ("gammaNet","gammaPositive","gammaNegative","gammaTotal","callWall","putWall",
                 "gammaFlip","zeroGamma","gammaFlipRoots","gammaScenario"):
      p[key]=None
     p["gammaFlipStatus"]="Paginación incompleta o interés abierto insuficiente"
     p["gammaRegime"]="UNAVAILABLE · OI insuficiente"
    profiles.append(p)
  if not profiles:return None
  return {"ticker":underlying,"name":underlying,"spot":spot,"profiles":profiles,
          "termStructure":[{"bucket":p.get("bucket"),"expiration":p.get("expiration"),"dte":p.get("daysToExpiry"),"ivAtm":p.get("ivAtm")} for p in profiles],
          "zeroDteVolume":next((p.get("totalVolume") for p in profiles if p.get("bucket")=="0DTE"),None),
          "asOf":clock.isoformat(),"source":"Massive Options Snapshot","sourceUrl":"https://massive.com/docs/rest/options/overview","dataStatus":"SNAPSHOT · Massive","referenceOnly":False,
          "method":"Massive full-chain snapshot; OI/volume/IV/Greeks supplied by provider. GEX/Gamma Flip/DEX are calculated from the returned chain."}
 except Exception as e:
  print("MASSIVE OPTIONS",underlying,type(e).__name__);return None

def _cboe_option_chain(sym):
 """No-key fallback to Cboe's public delayed options chain."""
 try:
  symbol=str(sym).upper()
  url_symbol={"SPX":"_SPX","NDX":"_NDX","RUT":"_RUT","DJX":"_DJX","VIX":"_VIX"}.get(symbol,symbol)
  payload=get("https://cdn.cboe.com/api/global/delayed_quotes/options/"+requests.utils.quote(url_symbol,safe="")+".json",h={"Accept":"application/json","User-Agent":"Mozilla/5.0 MacroTerminal/6.0"}).json()
  data=payload.get("data",{}) if isinstance(payload,dict) else {}
  raw=data.get("options") or data.get("options_chain") or []
  if not isinstance(raw,list) or not raw:raise ValueError("Cboe returned no option rows")
  spot_symbol={"SPX":"^GSPC","NDX":"^NDX","RUT":"^RUT","DJX":"^DJI","VIX":"^VIX"}.get(symbol,symbol)
  quote=chart(spot_symbol);q=(quote or {}).get("indicators",{}).get("quote",[{}])[0].get("close",[]) if quote else []
  spot=next((float(v) for v in reversed(q) if v is not None),None)
  spot_from_yahoo=spot is not None
  qmeta=data.get("quote") or payload.get("quote") or {}
  if spot is None:
   for k in ("current_price","last","last_price","close","price","underlying_price"):
    spot=num(qmeta.get(k) or data.get(k) or payload.get(k))
    if spot is not None and spot>0:break
  reference_index_spot=spot if symbol=='DJX' and spot is not None and spot>3000 else None
  if symbol=="DJX" and spot is not None and spot>3000:
   spot=spot/100.0  # DJX option strikes are 1/100 of the DJI price index (Cboe contract specification).
  if spot is None or spot<=0:raise ValueError("Cboe spot price unavailable")
  today=datetime.now(timezone.utc).date();groups={}
  for x in raw:
   code=str(x.get("option") or x.get("symbol") or x.get("option_symbol") or "")
   mt=re.search(r"(\d{6})([CP])(\d{8})$",code)
   if not mt:continue
   try:
    ex=datetime.strptime(mt.group(1),"%y%m%d").replace(tzinfo=timezone.utc)
    if os.getenv('MACRO_V7')=='1':
     am=symbol in ('SPX','NDX','RUT','DJX','VIX') and not any(w in code for w in ('SPXW','NDXP','RUTW','DJXW','VIXW'))
     ex=ex.replace(tzinfo=ZoneInfo('America/New_York'),hour=9 if am else 16,minute=30 if am else 0).astimezone(timezone.utc)
   except ValueError:continue
   if ex.date()<today or (ex.date()-today).days>100:continue
   typ=mt.group(2);strike=int(mt.group(3))/1000.0
   oi_raw=num(x.get("open_interest") if x.get("open_interest") is not None else x.get("openInterest"))
   vol_raw=num(x.get("volume"));iv_raw=num(x.get("iv") if x.get("iv") is not None else x.get("implied_volatility"))
   iv=(iv_raw/100.0 if iv_raw is not None and iv_raw>3 else iv_raw) if iv_raw is not None and iv_raw>0 else None
   delta=num(x.get("delta"));gamma=num(x.get("gamma"));vega=num(x.get("vega"));theta=num(x.get("theta"))
   provider_greeks_available=any(v is not None for v in (delta,gamma,vega,theta))
   bid=num(x.get("bid"));ask=num(x.get("ask"));last=num(x.get("last_trade_price") or x.get("lastPrice"))
   T=max((ex-datetime.now(timezone.utc)).total_seconds()/31536000,1/3650);vanna=charm=None
   if iv is not None and 0<iv<3:
    cd,cg,vanna,charm=_bs_greeks(spot,strike,T,iv,0.04,typ)
    if delta is None:delta=cd
    if gamma is None:gamma=cg
   if iv is None:
    mark=(bid+ask)/2 if bid is not None and ask is not None and bid>0 and ask>=bid else last
    if mark is not None and mark>0:
     iv=_implied_volatility(mark,spot,strike,T,0.04,typ)
     if iv is not None and iv>0:
      cd,cg,vanna,charm=_bs_greeks(spot,strike,T,iv,0.04,typ)
      if delta is None:delta=cd
      if gamma is None:gamma=cg
   groups.setdefault(ex.date().isoformat(),[]).append({"strike":strike,"openInterest":oi_raw if oi_raw is not None else 0,"oiDataAvailable":oi_raw is not None,
    "volume":vol_raw if vol_raw is not None else 0,"iv":iv,"ivDataAvailable":iv is not None and 0<iv<3,"ivProviderAvailable":iv_raw is not None and iv_raw>0,
    "greeksProviderAvailable":provider_greeks_available,"greeksAvailable":all(v is not None for v in (delta,gamma,vega)),
    "gamma":gamma,"delta":delta,"vanna":vanna,"charm":charm,"vega":vega,"theta":theta,"type":typ,"expiration":ex,"bid":bid,"ask":ask,"lastPrice":last,"contractSymbol":code})
  if not groups:raise ValueError("Cboe chain did not contain parseable expirations")
  exps=sorted(groups);buckets=[]
  for label,pred in (("0DTE",lambda d:d==0),("NEXT",lambda d:0<d<=7),("7-30D",lambda d:7<d<=30),("30-90D",lambda d:30<d<=90)):
   matches=[e for e in exps if pred((datetime.fromisoformat(e).date()-today).days)]
   if matches:buckets.append((label,matches[0]))
  if not buckets:buckets=[("NEXT",exps[0])]
  profiles=[];all_raw=[]
  for label,exs in buckets[:4]:
   rows=groups[exs];oi_cov=sum(x["oiDataAvailable"] for x in rows)/len(rows) if rows else 0
   if not rows or oi_cov<0.65:continue
   exp=max(x['expiration'] for x in rows) if os.getenv('MACRO_V7')=='1' else datetime.fromisoformat(exs).replace(tzinfo=timezone.utc)
   if os.getenv('MACRO_V7')=='1':
    rows=[x for x in rows if x['expiration']>datetime.now(timezone.utc)]
    if not rows:continue
   p=_option_summary(rows,spot,exp);p["bucket"]=label
   if os.getenv('MACRO_V7')=='1':p['expirationAt']=exp.isoformat()
   p["oiCoveragePct"]=round(oi_cov*100,1);p["ivCoveragePct"]=round(sum(x["ivDataAvailable"] for x in rows)/len(rows)*100,1)
   p["providerIvCoveragePct"]=round(sum(x["ivProviderAvailable"] for x in rows)/len(rows)*100,1)
   p["providerGreeksCoveragePct"]=round(sum(x["greeksProviderAvailable"] for x in rows)/len(rows)*100,1)
   p["greeksCoveragePct"]=round(sum(x["greeksAvailable"] for x in rows)/len(rows)*100,1)
   p["dataStatus"]="REAL / DELAYED · Cboe public chain; provider Greeks + modeled missing values";p["source"]="Cboe delayed options chain"
   profiles.append(p);all_raw.extend(rows)
  if not profiles:raise ValueError("Cboe chain has insufficient OI coverage for selected expirations")
  for p in profiles:
   rr=[x for x in all_raw if x.get("expiration") and x["expiration"].date().isoformat()==p.get("expiration")]
   co=sum(x["openInterest"] for x in rr if x["type"]=="C");po=sum(x["openInterest"] for x in rr if x["type"]=="P")
   cv=sum(x["volume"] for x in rr if x["type"]=="C");pv=sum(x["volume"] for x in rr if x["type"]=="P")
   p["putCallOi"]=po/co if co else None;p["putCallVolume"]=pv/cv if cv else None;p["putCallVol"]=p["putCallVolume"];p["totalVolume"]=cv+pv
  return {"name":symbol,"ticker":symbol,"spot":spot,"expiration":profiles[0].get("expiration"),"profiles":profiles,
   "termStructure":[{"bucket":p.get("bucket"),"expiration":p.get("expiration"),"dte":p.get("daysToExpiry"),"ivAtm":p.get("ivAtm")} for p in profiles],
   "method":"Cboe public delayed options chain. OI/volume/IV and Greeks supplied by Cboe where available; missing Greeks modeled. GEX/Gamma Flip/DEX remain calculated proxies.",
   "source":"Cboe delayed options chain","sourceUrl":"https://cdn.cboe.com/api/global/delayed_quotes/options/"+url_symbol+".json","dataStatus":"REAL / DELAYED · Cboe public options chain","asOf":payload.get("timestamp"),
   "observedAt":payload.get("timestamp"),"publishedAt":None,"fetchedAt":datetime.now(timezone.utc).isoformat(),"timestampConvention":"Provider timestamp; original timezone retained as supplied", "spotSource":"Yahoo Finance" if spot_from_yahoo else "Cboe",
   "referenceIndex":{"name":"DJIA","symbol":"^DJI","price":reference_index_spot,"source":"Yahoo Finance" if spot_from_yahoo else "Cboe"} if symbol=='DJX' else None}
 except Exception as e:
  msg="Cboe options "+str(sym)+": "+type(e).__name__+" ("+str(e)[:90]+")"
  if msg not in _OPTIONS_PROVIDER_ERRORS:_OPTIONS_PROVIDER_ERRORS.append(msg)
  print("CBOE OPTIONS",sym,type(e).__name__,str(e)[:150]);return None

def _ndx_monthly_open(sym,root,expiry,today):
 # Restrict this approximation to the documented standard NDX third Friday.
 # Exclude the last week, where the trading cutoff and special opens matter most.
 return (sym==root=="NDX" and expiry.weekday()==4 and 15<=expiry.day<=21
         and (expiry-today).days>7)


def _paired_index_gamma(rows,spot,years):
 # Under the European constant-IV model call/put gamma is identical at
 # the same K,T. Only use the opposite quoted leg in this one class.
 quoted={(x['strike'],x['type']):x['iv'] for x in rows if x.get('ivProviderAvailable')}
 count=0
 for row in rows:
  if row.get('iv') is not None or not row.get('oiDataAvailable') or row['openInterest']<=0:continue
  iv=quoted.get((row['strike'],'P' if row['type']=='C' else 'C'))
  if not iv:continue
  gamma=_bs_greeks(spot,row['strike'],years,iv,.04,row['type'])[1]
  if gamma is None or not math.isfinite(gamma):continue
  row.update(gamma=gamma,modelIv=iv)
  count+=1
 return count


def opt(sym):
 try:
  yahoo_symbol={'SPX':'^SPX','NDX':'^NDX','DJX':'^DJX','RUT':'^RUT','VIX':'^VIX'}.get(sym,sym)
  base=_yahoo_option_chain(yahoo_symbol)
  if not base:return None
  recognized=(base.get('quote') or {}).get('symbol')
  if recognized and recognized.upper()!=yahoo_symbol.upper():
   _OPTIONS_PROVIDER_ERRORS.append(f"Yahoo options {yahoo_symbol}: mismatched quote symbol")
   return None
  spot=num(base.get("quote",{}).get("regularMarketPrice") or base.get("quote",{}).get("postMarketPrice"))
  expirations=[int(x) for x in (base.get("expirationDates") or [])]
  now=datetime.now(timezone.utc)
  today=now.astimezone(ZoneInfo("America/New_York")).date()
  quote_time=base.get("quote",{}).get("regularMarketTime")
  quote_time=datetime.fromtimestamp(quote_time,tz=timezone.utc) if type(quote_time) in (int,float) and quote_time>0 else None
  valuation_time=quote_time if quote_time and quote_time<=now else now
  expirations=[x for x in expirations if datetime.fromtimestamp(x,tz=timezone.utc).date()>=today]
  if not spot or not expirations:return None
  monthly=[x for x in expirations if datetime.fromtimestamp(x,tz=timezone.utc).weekday()==4 and 15<=datetime.fromtimestamp(x,tz=timezone.utc).day<=21]
  # Keep a compact but useful horizon: 0DTE (when available), next, 7-30D and 30-90D.
  buckets=[]
  for ex in expirations:
   d=datetime.fromtimestamp(ex,tz=timezone.utc);days=(d.date()-today).days
   if days==0: bucket="0DTE"
   elif days<=7: bucket="NEXT"
   elif days<=30: bucket="7-30D"
   elif days<=90: bucket="30-90D"
   else: bucket=None
   if bucket and bucket not in [b[0] for b in buckets]:buckets.append((bucket,ex))
  if not buckets:buckets=[("NEXT",expirations[0])]
  # Standard monthly contracts often carry the usable OI while the first
  # weekly expiry in the same window is an empty or very thin Yahoo sample.
  # Keep 0DTE/NEXT intact, but select a listed monthly for each wider band.
  for i,(label,chosen) in enumerate(buckets):
   if label not in ('7-30D','30-90D'):continue
   candidate=max((x for x in monthly if
      (7 < (datetime.fromtimestamp(x,tz=timezone.utc).date()-today).days <= 30 if label=='7-30D'
       else 30 < (datetime.fromtimestamp(x,tz=timezone.utc).date()-today).days <= 90)),default=None)
   if candidate is not None:buckets[i]=(label,candidate)
  selected=[]
  for label,ex in buckets:
   if ex not in selected:selected.append(ex)
  # Weekly buckets must not crowd out the standard monthly expirations, where
  # Yahoo often has substantially better OI coverage. At most six requests.
  for mex in monthly[:2]:
   if mex not in selected:selected.append(mex)
  profiles=[]
  roots_allowed={"SPX":{"SPX","SPXW","SPXO"},"NDX":{"NDX","NDXP"},"DJX":{"DJX","DJXW"},
                 "VIX":{"VIX","VIXW"},"RUT":{"RUT","RUTW"}}.get(sym,{sym})
  for ex in selected[:6]:
   chain=_yahoo_option_chain(yahoo_symbol,ex)
   if not chain:continue
   # Yahoo nests calls/puts under options[], not at the result root.
   expiry_rows=next((item for item in chain.get('options',[]) if item.get('expirationDate')==ex),None)
   if expiry_rows is None:continue
   expiry_date=datetime.fromtimestamp(ex,tz=timezone.utc).date()
   classes={}
   rejected=0
   seen=set()
   for side, kind in (('calls','C'),('puts','P')):
    for contract in expiry_rows.get(side,[]) or []:
     identifier=contract.get('contractSymbol') or ''
     match=re.fullmatch(r'([A-Z0-9]+)(\d{6})([CP])(\d{8})',identifier)
     if (not match or match[1] not in roots_allowed or match[2]!=expiry_date.strftime('%y%m%d')
             or match[3]!=kind or num(contract.get('strike'))!=int(match[4])/1000 or identifier in seen):
      rejected+=1
      continue
     code=match[1]
     seen.add(identifier)
     classes.setdefault(code,{'calls':[],'puts':[]})[side].append(contract)
   for contract_code,expiry_rows in classes.items():
    expiry_date=datetime.fromtimestamp(ex,tz=timezone.utc).date()
    roots=sorted({re.sub(r'\d{6}[CP]\d{8}$','',str(x.get('contractSymbol') or sym))
                  for key in ('calls','puts') for x in (expiry_rows.get(key,[]) or [])})
    root=roots[0] if len(roots)==1 else None
    am_settled=root in ('SPX','SPXO','NDX','RUT','DJX')
    monthly_open=_ndx_monthly_open(sym,root,expiry_date,today)
    expiry_at=datetime(expiry_date.year,expiry_date.month,expiry_date.day,
                       9 if am_settled else 16,30 if am_settled else 0,
                       tzinfo=ZoneInfo('America/New_York')).astimezone(timezone.utc)
    rows=[]
    for typ,key in (("C","calls"),("P","puts")):
     for x in expiry_rows.get(key,[]) or []:
      K=num(x.get("strike"));oi_raw=num(x.get("openInterest"));vol_raw=num(x.get("volume"));iv_raw=num(x.get("impliedVolatility"))
      if not K:continue
      # Yahoo's near-zero solver floor is not an identified volatility estimate.
      bid=num(x.get("bid"));ask=num(x.get("ask"))
      # Solver-floor IVs with an empty/crossed quote are not usable volatility.
      iv_provider_available=iv_raw is not None and 0.0001<iv_raw<3 and bid is not None and ask is not None and 0<bid<=ask
      T=(expiry_at-valuation_time).total_seconds()/(365*86400)
      bid=num(x.get("bid"));ask=num(x.get("ask"));last_price=num(x.get("lastPrice"))
      mark=(bid+ask)/2 if bid is not None and ask is not None and bid>0 and ask>=bid else last_price
      iv=iv_raw if iv_provider_available else None
      # Do not model unverified same-day / AM / VIX expiries. Keep provider IV
      # separate from the European-model equivalent IV fitted to returned quotes.
      if iv is None and expiry_date>today and (not am_settled or monthly_open) and sym!='VIX':
       iv=_midpoint_model_iv(bid,ask,spot,K,T,typ)
      iv_source='provider' if iv_provider_available else 'midpoint_model' if iv is not None else None
      oi=oi_raw if oi_raw is not None else 0;vol=vol_raw if vol_raw is not None else 0
      delta,gamma,vanna,charm=_bs_greeks(spot,K,T,iv if iv is not None and iv<3 else (iv/100 if iv is not None else None),0.04,typ)
      sigma=(iv if iv<3 else iv/100) if iv is not None and iv>0 else None
      vega=None
      if sigma and sigma>0 and spot>0 and K>0 and T>0:
       try:
        d1=(math.log(spot/K)+(0.04+0.5*sigma*sigma)*T)/(sigma*math.sqrt(T))
        vega=float(_norm_pdf(d1))*spot*math.sqrt(T)
       except (ValueError,ZeroDivisionError,OverflowError):
        vega=None
      rows.append({"strike":K,"openInterest":oi,"oiDataAvailable":oi_raw is not None,"volume":vol,"volumeDataAvailable":vol_raw is not None,"iv":iv,"ivDataAvailable":iv is not None,
       "ivProviderAvailable":iv_provider_available,"ivSource":iv_source,"greeksProviderAvailable":False,"greeksAvailable":all(v is not None for v in (delta,gamma,vega)),
       "gamma":gamma,"delta":delta,"vanna":vanna,"charm":charm,"vega":vega,"type":typ,"expiration":ex,"bid":num(x.get("bid")),"ask":num(x.get("ask")),"lastPrice":num(x.get("lastPrice")),"contractSymbol":x.get("contractSymbol"),"contractRoot":contract_code})
    oi_coverage=sum(x.get("oiDataAvailable",False) for x in rows)/len(rows) if rows else 0
    if rows:
     paired=0
     if monthly_open or (sym=="NDX" and root=="NDXP" and expiry_date>today):
      paired=_paired_index_gamma(rows,spot,(expiry_at-valuation_time).total_seconds()/31536000)
     p=_option_summary(rows,spot,expiry_at,valuation_time=valuation_time,reprice=True);p["bucket"]=next((b for b,e in buckets if e==ex),"OTHER")
     p["oiCoveragePct"]=round(oi_coverage*100,1)
     p['chainQuality']={'receivedContracts':len(rows),'distinctStrikes':len({x['strike'] for x in rows}),
         'positiveOiContracts':sum(x['openInterest']>0 for x in rows),
         'missingOiContracts':sum(not x['oiDataAvailable'] for x in rows),
         'validBidAskContracts':sum(x['bid'] is not None and x['ask'] is not None and 0<x['bid']<=x['ask'] for x in rows),
         'validProviderIvContracts':sum(x['ivProviderAvailable'] for x in rows),
         'modeledMidpointIvContracts':sum(x['ivSource']=='midpoint_model' for x in rows),
         'unknownMarketCoverage':True, 'bidAskObservedAt':None,'rejectedContractsAcrossClasses':rejected}
     _option_observed_fields(p,rows)
     p['ivMethod']='Provider IV or European spot-model equivalent IV fitted to returned bid/ask midpoint; quote sync unknown; r=4%, q=0. No last-trade input; American-style early exercise not modeled.'
     p["ivCoveragePct"]=round(sum(x.get("ivDataAvailable",False) for x in rows)/len(rows)*100,1)
     p["providerIvCoveragePct"]=round(sum(x.get("ivProviderAvailable",False) for x in rows)/len(rows)*100,1)
     p["providerGreeksCoveragePct"]=0
     p["greeksCoveragePct"]=round(sum(x.get("greeksAvailable",False) for x in rows)/len(rows)*100,1)
     p['chainQuality']['pairedGammaContracts']=paired
     if paired:p['ivMethod']+=' Gamma only: same strike opposite quoted leg IV under European parity. Excluded from ATM IV.'
     p['expirationPrecision']='assumed_nasdaq_open' if monthly_open else 'assumed_standard_close'
     p['expirationAt']=expiry_at.isoformat()
     p['valuationAt']=valuation_time.isoformat()
     # Yahoo supplies the expiration date only. The regular-session close is a
     # modeling convention, and same-day/AM/mixed-root gamma remains excluded.
     p['contractRoots']=roots
     if len(roots)==1:p['contractCode']=roots[0]
     reason=('Sin modelo de gamma 0DTE con la hora de Yahoo sin verificar' if expiry_date==today else
             'VIX requiere valoración sobre forward, no el modelo spot' if sym=='VIX' else
             'La respuesta combina clases de contrato con convenciones distintas' if len(roots)>1 else
             'La clase AM requiere valoración específica del cierre anterior' if am_settled and not monthly_open else None)
     if reason:
      p['expectedRangeUnavailable']=reason
      for k in ('gammaFlip','zeroGamma','gammaNet','gammaPositive','gammaNegative','gammaTotal','expectedMove','expectedMovePct','atmGamma','atmDelta','atmVega','atmCharm','dexProxy','vannaProxy','charm'):
       p[k]=None
      p['gammaFlipStatus']='Sin modelo: '+reason
      p['gammaFlipRoots']=[]
      for row in p.get('strikeMap',[]):row['gex']=None
      p['topGexStrikes']=[]
      p['gammaRegime']='UNAVAILABLE · settlement time not verified'
     if not (p.get('callOi') or p.get('putOi')):
      for k in ('gammaNet','gammaPositive','gammaNegative','gammaTotal','callWall','putWall','callWallOi','putWallOi','maxPain','maxPainDistance','maxPainDistancePct'):
       p[k]=None
      p['oiStatus']='La fuente informa OI cero en todos los strikes; no permite identificar concentraciones ni exposición.'
      for row in p.get('strikeMap',[]):row['gex']=None
      p['topGexStrikes']=[]
     p['modelScope']='MUESTRA YAHOO · exposición sobre contratos con OI informado'
     if oi_coverage<1:
      p['modelScope']+=f' · {oi_coverage:.1%} de las filas recibidas con OI informado'
     p['gexCurrency']='USD';p['gexUnit']='USD per 1% underlying move'
     # OI concentrations and expiry payout do not require IV or gamma.
     # Mixed contract classes must still not be combined into one payout.
     if len(roots)>1 or not (p.get('callOi') or p.get('putOi')):
      for k in ('maxPain','maxPainDistance','maxPainDistancePct','callWall','putWall','callWallOi','putWallOi'):
       p[k]=None
     gamma_oi_coverage=p.get('gammaOiCoveragePct') or 0
     if reason or gamma_oi_coverage<90 or oi_coverage<.8:
      if reason:
       p.pop('partialGamma',None)
      elif oi_coverage<.8 and any(q.get('oiDataAvailable') and q.get('openInterest',0)>0 for q in rows):
       _partial_gamma(p,'Interés abierto incompleto en la muestra Yahoo')
      for k in ('gammaNet','gammaPositive','gammaNegative','gammaTotal','callWall','putWall','dexProxy','vannaProxy','charm'):
       p[k]=None
      p['positiveZones']=[];p['negativeZones']=[]
     if reason or oi_coverage<.8 or not (p.get('callOi') or p.get('putOi')):
      for k in ('gammaFlip','zeroGamma','gammaFlipDistance','gammaFlipDistancePct'):
       p[k]=None
      p['gammaFlipRoots']=[];p.pop('gammaScenario',None)
      if not reason:p['gammaFlipStatus']='Interés abierto incompleto o sin posiciones positivas'
      p['gammaRegime']='UNAVAILABLE · modelo sin cobertura suficiente'
      p['gammaEffect']='No se publica exposición sin cobertura suficiente'
     elif p.get('gammaFlip') is not None and not (p.get('gammaSample') or {}).get('partial'):
      p['gammaFlipStatus']='MODELO SOBRE MUESTRA YAHOO · posición de dealers no observada'
     if (p.get('callOi') or p.get('putOi')) and len(roots)<=1:p['oiStatus']='Max Pain y muros: cálculo sobre el OI devuelto por Yahoo; cobertura del mercado completo no verificada. GEX y Gamma Flip son escenarios modelados de la misma muestra cuando hay IV suficiente.'
     p["dataStatus"]="PARCIAL / DELAYED · Yahoo sample; derived levels describe only that sample"
     profiles.append(p)
  if not profiles:return None
  captured=datetime.now(timezone.utc).isoformat()
  return {"name":("USO · ETF proxy WTI" if sym=="USO" else sym),"ticker":sym,"spot":spot,"expiration":profiles[0]['expiration'],"monthlyExpiration":datetime.fromtimestamp(monthly[0],tz=timezone.utc).date().isoformat() if monthly else None,"profiles":profiles,
          "asOf":captured,"fetchedAt":captured,"observedAt":None,"oiObservedAt":None,
          "requestedSymbol":yahoo_symbol,"recognizedSymbol":recognized,
          "quoteObservedAt":quote_time.isoformat() if quote_time else None,
          "timestampConvention":"Fecha de captura separada del precio de referencia. Se valora a la hora del último precio del subyacente cuando se conoce. Yahoo no acredita fecha de OI ni sincronía de bid/ask.",
          "dataStatus":"DELAYED · Yahoo snapshot; OI observation time not supplied",
          "method":"Yahoo Finance public option chain · OI/volume/IV + Black-Scholes Greeks. GEX/Gamma Flip/DEX/Vanna/Charm are modeled proxies, not observed dealer positioning. Model uses r=4%, q=0 and date-only expiries; no modeled 0DTE, VIX or mixed-root levels.","source":"Yahoo Finance public option chain","sourceUrl":"https://finance.yahoo.com/quote/"+requests.utils.quote(yahoo_symbol,safe='')+"/options/","gammaNote":"GEX by strike is an exposure model based on public OI, IV and model gamma; call/put walls are OI concentrations and do not guarantee support/resistance."}
 except Exception as e:
  print("OPTIONS_CHAIN",sym,type(e).__name__,str(e)[:180]); return None



H={"User-Agent":"MacroTerminal/6.0","Accept-Language":"en-US,en;q=0.9"}; T=25
def get(u,p=None,h=None):
 x=dict(H); x.update(h or {}); r=requests.get(u,params=p or {},headers=x,timeout=T); r.raise_for_status(); return r
def post(u,j,h=None):
 x=dict(H); x.update(h or {}); r=requests.post(u,json=j,headers=x,timeout=T); r.raise_for_status(); return r
def num(v):
 try:return float(re.sub(r"[^0-9+.-]","",str(v).replace(",",""))) if v not in (None,"") else None
 except:return None
def zscore(a,c):
 a=[float(x) for x in a if x is not None]
 if len(a)<8:return None
 m=sum(a)/len(a); sd=(sum((x-m)**2 for x in a)/max(1,len(a)-1))**.5
 return (c-m)/sd if sd else 0
def chart(sym):
 try:return (get("https://query1.finance.yahoo.com/v8/finance/chart/"+requests.utils.quote(sym,safe=""),{"range":"3mo","interval":"1d"}).json().get("chart",{}).get("result") or [None])[0]
 except Exception:return None
def yahoo_ytd(sym):
 try:
  u="https://query1.finance.yahoo.com/v8/finance/chart/"+requests.utils.quote(sym,safe="")
  # Request enough history to retain the final observable close of the prior
  # calendar year.  Using the first price returned in January silently changes
  # the YTD base when a market was closed or the provider omits a session.
  j=get(u,{"range":"2y","interval":"1d"}).json().get("chart",{}).get("result",[])
  if not j:return None
  r=j[0];ts=r.get("timestamp") or [];q=(r.get("indicators",{}).get("quote") or [{}])[0].get("close") or []
  rows=[]
  for t,v in zip(ts,q):
   if v is None:continue
   d=datetime.fromtimestamp(float(t),tz=timezone.utc).date()
   rows.append((d,float(v)))
  if not rows:return None
  year=datetime.now(timezone.utc).year
  prior=[(d,v) for d,v in rows if d.year==year-1]
  if not prior:return None
  start=prior[-1]
  last=rows[-1][1]
  return {"changeYtd":(last/start[1]-1)*100,"ytdStart":start[1],"last":last,
          "ytdBaseDate":start[0].isoformat(),"ytdDate":rows[-1][0].isoformat(),
          "ytdMethod":"Último cierre observable del año natural anterior"}
 except Exception as e:
  print("YTD",sym,type(e).__name__,str(e)[:120]);return None

def update_fx(feed):
 sy={"EUR":"EURUSD=X","GBP":"GBPUSD=X","JPY":"USDJPY=X","AUD":"AUDUSD=X","NZD":"NZDUSD=X","CAD":"USDCAD=X","CHF":"USDCHF=X"}
 out={}
 for c,sym in sy.items():
  try:
   r=chart(sym); q=[float(x) for x in (r or {}).get("indicators",{}).get("quote",[{}])[0].get("close",[]) if x is not None]
   if len(q)<22:continue
   ytd=yahoo_ytd(sym) or {}
   vals={"change1d":(q[-1]/q[-2]-1)*100,"change3s":(q[-1]/q[-4]-1)*100,
         "change5s":(q[-1]/q[-6]-1)*100,"change21s":(q[-1]/q[-22]-1)*100,
         "changeYtd":ytd.get("changeYtd")}
   # USDJPY/USDCAD/USDCHF are quoted as USD in the numerator:
   # invert their return so every named currency is measured as strength versus USD.
   if c in ("JPY","CAD","CHF"):
    for k,v in list(vals.items()):
     if v is not None:vals[k]=-v
   stamps=(r or {}).get("timestamp") or []
   observed=datetime.fromtimestamp(float(stamps[-1]),tz=timezone.utc).date().isoformat() if stamps else None
   vals.update({"pair":sym,"last":q[-1],"change1w":vals["change5s"],"change15d":(q[-1]/q[-16]-1)*100,"change1m":vals["change21s"],"observedAt":observed,"source":"Yahoo Finance public FX quote"})
   if c in ("JPY","CAD","CHF") and vals.get("change15d") is not None:vals["change15d"]=-vals["change15d"]
   out[c]=vals
  except Exception as e:print("FX",c,type(e).__name__,str(e)[:120])
 # The USD line is a DXY basket proxy; do not fabricate zero returns when data is missing.
 try:
  sym="DX-Y.NYB";r=chart(sym);q=[float(x) for x in (r or {}).get("indicators",{}).get("quote",[{}])[0].get("close",[]) if x is not None]
  if len(q)>=22:
   ytd=yahoo_ytd(sym) or {}
   vals={"change1d":(q[-1]/q[-2]-1)*100,"change3s":(q[-1]/q[-4]-1)*100,"change5s":(q[-1]/q[-6]-1)*100,
         "change21s":(q[-1]/q[-22]-1)*100,"changeYtd":ytd.get("changeYtd")}
   stamps=(r or {}).get("timestamp") or []
   observed=datetime.fromtimestamp(float(stamps[-1]),tz=timezone.utc).date().isoformat() if stamps else None
   vals.update({"pair":"DXY proxy","last":q[-1],"change1w":vals["change5s"],"change15d":(q[-1]/q[-16]-1)*100,"change1m":vals["change21s"],"observedAt":observed,
                "source":"Yahoo Finance · DXY basket proxy","note":"DXY aproxima el USD frente a una cesta; no equivale a una cotización bilateral."})
   out["USD"]=vals
 except Exception as e:print("FX USD DXY",type(e).__name__,str(e)[:120])
 if not out:
  out["USD"]={"pair":"DXY proxy","change1d":None,"change3s":None,"change5s":None,"change21s":None,"changeYtd":None,
              "change1w":None,"change15d":None,"change1m":None,"source":"DXY unavailable"}
 feed["fx"]={"updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),"currencies":out,
   "method":"Fuerza normalizada frente al USD: 1D, 3S, 5S, 21S y YTD. Para JPY/CAD/CHF se invierte el retorno del par cotizado. USD usa DXY como proxy explícito. Un retorno con observedAt vencido se excluye del sesgo relativo; los retornos de mercado son confirmación, no causalidad.",
   "freshnessPolicy":"FX diario: máximo 5 días naturales desde observedAt; macro: cada indicador se invalida según su frecuencia y no se sustituye por cero."}

def cot_rows(dataset,where,limit=260):
 try:
  h={"X-App-Token":os.getenv("CFTC_APP_TOKEN")} if os.getenv("CFTC_APP_TOKEN") else {}
  return get("https://publicreporting.cftc.gov/resource/"+dataset+".json",{
   "$limit":str(limit),
   "$order":"report_date_as_yyyy_mm_dd DESC",
   "$where":where
  },h).json()
 except Exception as e:
  print("COT_ROWS",dataset,type(e).__name__,str(e)[:160]); return []

def _cot_num(row,*keys):
 for k in keys:
  v=num(row.get(k))
  if v is not None:return v
 return None

def _cot_percentile(history,current,lookback=52):
 vals=[x.get("net") for x in history[:lookback] if x.get("net") is not None]
 # Do not label a short history as a 2-year/5-year percentile.
 minimum=max(8,int(lookback*0.8+0.999))
 if len(vals)<minimum or current is None:return None
 return round(100*sum(1 for v in vals if v<=current)/len(vals),1)

def _cot_z(history,current,lookback=52):
 vals=[x.get("net") for x in history[:lookback] if x.get("net") is not None]
 return zscore(vals,current) if len(vals)>=8 and current is not None else None

def _cot_category(row,pairs,oi=None):
 out={}
 oi=oi if oi is not None else _cot_num(row,"open_interest_all","open_interest")
 for key,label in pairs:
  lv=_cot_num(row,key+"_long_all",key+"_long",key.lower()+"_long_all",key.lower()+"_long")
  sv=_cot_num(row,key+"_short_all",key+"_short",key.lower()+"_short_all",key.lower()+"_short")
  sp=_cot_num(row,key+"_spread_all",key+"_spread",key.lower()+"_spread_all",key.lower()+"_spread")
  if lv is not None or sv is not None:
   lv=lv or 0; sv=sv or 0
   out[label]={
    "long":lv,"short":sv,"spread":sp,"net":lv-sv,
    "longPctOI":(lv/oi*100) if oi else None,
    "shortPctOI":(sv/oi*100) if oi else None,
    "spreadPctOI":(sp/oi*100) if oi and sp is not None else None
   }
 return out

def cot_one(rows,label,family,code,group):
 if not rows:return None
 if family=="TFF":
  primary=[
   ("dealer_positions","Dealer / Intermediarios"),
   ("asset_mgr_positions","Asset Managers"),
   ("lev_money_positions","Leveraged Funds"),
   ("other_rept_positions","Otros reportables"),
   ("nonrept_positions","No reportables")
  ]
 else:
  primary=[
   ("prod_merc_positions","Productores / Comerciantes"),
   ("swap_positions","Swap Dealers"),
   ("m_money_positions","Managed Money"),
   ("other_rept_positions","Otros reportables"),
   ("nonrept_positions","No reportables")
  ]

 def snapshot(r):
  oi=_cot_num(r,"open_interest_all","open_interest")
  cats=_cot_category(r,primary,oi)
  # The selected category is the one used in the dashboard headline.
  cat=cats.get(group)
  if not cat:
   # fallback by matching a shortened category label
   cat=next((v for k,v in cats.items() if group.lower() in k.lower()),None)
  lv=cat.get("long") if cat else None
  sv=cat.get("short") if cat else None
  if lv is None or sv is None:return None
  oi=_cot_num(r,"open_interest_all","open_interest")
  return {
   "date":str(r.get("report_date_as_yyyy_mm_dd",""))[:10],
   "net":lv-sv,"long":lv,"short":sv,"spread":cat.get("spread"),
   "openInterest":oi,
   "netPctOI":((lv-sv)/oi*100) if oi else None,
   "categories":cats
  }

 hist=[]
 for r in rows:
  s=snapshot(r)
  if s:hist.append(s)
 if not hist:return None
 cur=hist[0]; prev=hist[1] if len(hist)>1 else None; prev4=hist[4] if len(hist)>4 else None
 net=cur["net"]
 percentile52=_cot_percentile(hist,net,52)
 percentile104=_cot_percentile(hist,net,104)
 percentile260=_cot_percentile(hist,net,260)
 z52=_cot_z(hist,net,52)
 lo52=min((x["net"] for x in hist[:52] if x["net"] is not None),default=None)
 hi52=max((x["net"] for x in hist[:52] if x["net"] is not None),default=None)
 if percentile52 is None:state="SIN HISTÓRICO SUFICIENTE"
 elif percentile52>=90:state="EXTREMO · percentil alto"
 elif percentile52<=10:state="EXTREMO · percentil bajo"
 elif percentile52>=75:state="Sesgo alto"
 elif percentile52<=25:state="Sesgo bajo"
 else:state="Zona intermedia"

 return {
  "name":label,"reportDate":cur["date"],"net":net,"long":cur["long"],"short":cur["short"],"spread":cur.get("spread"),
  "openInterest":cur.get("openInterest"),"netPctOI":cur.get("netPctOI"),
  "zScore":z52,"z52":z52,"percentile52":percentile52,"percentile104":percentile104,"percentile260":percentile260,
  "netChange":net-(prev["net"] if prev else net),
  "change1w":net-(prev["net"] if prev else net),
  "change4w":net-(prev4["net"] if prev4 else net),
  "range52Min":lo52,"range52Max":hi52,
  "reading":("Largos netos" if net>0 else "Cortos netos" if net<0 else "Neutro"),
  "state":state,"traderGroup":group,"reportFamily":family,
  "contractCode":code,
  "contract":str(rows[0].get("contract_market_name") or rows[0].get("market_and_exchange_names") or ""),
  "history":hist[:260],
  "historyWeeks":len(hist),
  "historyPolicy":"260 semanas almacenadas · 52 semanas por defecto en pantalla",
  "categories":cur.get("categories") or {}
 }

def update_cot(feed):
 cfg=[
  ("S&P 500 E-Mini","gpe5-46if","13874A","Leveraged Funds","TFF"),
  ("Nasdaq-100","gpe5-46if","209742","Leveraged Funds","TFF"),
  ("Dow Jones","gpe5-46if","124603","Leveraged Funds","TFF"),
  ("DXY · USD Index","gpe5-46if","098662","Leveraged Funds","TFF"),
  ("Euro FX","gpe5-46if","099741","Leveraged Funds","TFF"),
  ("Bitcoin · CME","gpe5-46if","133741","Leveraged Funds","TFF"),
  ("Ether · CME","gpe5-46if","146021","Leveraged Funds","TFF"),
  ("Oro","72hh-3qpy","088691","Managed Money","Disaggregated"),
  ("Plata","72hh-3qpy","084691","Managed Money","Disaggregated"),
  ("WTI","72hh-3qpy","067651","Managed Money","Disaggregated"),
  ("Brent","72hh-3qpy","06765T","Managed Money","Disaggregated")
 ]
 out=[];errors=[]
 for name,ds,code,group,fam in cfg:
  rows=cot_rows(ds,"cftc_contract_market_code='"+code+"'",260)
  x=cot_one(rows,name,fam,code,group) if rows else None
  if x:out.append(x)
  else:errors.append(name)
 if out:
  feed["cot"]={
   "updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),
   "markets":out,
   "source":"CFTC Public Reporting Environment",
   "sourceUrl":"https://publicreporting.cftc.gov/",
   "method":"COT semanal. La cabecera usa Leveraged Funds para TFF y Managed Money para Disaggregated. Se conservan hasta 260 observaciones semanales por mercado.",
   "historyDefaultWeeks":52,
   "historyStoredWeeks":260,
   "releaseContext":"Datos de cada martes; publicación general viernes 15:30 ET. El histórico sirve para contexto semanal/mensual, no para timing intradía.",
   "errors":errors
  }

def finra_access_token():
 try:
  client_id=os.getenv("FINRA_API_CLIENT_ID")
  client_secret=os.getenv("FINRA_API_CLIENT_SECRET")
  if client_id and client_secret:
   r=requests.post("https://ews.fip.finra.org/fip/rest/ews/oauth2/access_token",data={"grant_type":"client_credentials"},auth=(client_id,client_secret),headers={"User-Agent":"MacroTerminal/6.0","Accept":"application/json","Content-Type":"application/x-www-form-urlencoded"},timeout=T)
   r.raise_for_status()
   return r.json().get("access_token")
  return os.getenv("FINRA_API_TOKEN")
 except Exception as e:
  print("FINRA AUTH",type(e).__name__,str(e)[:180])
  return None

def _deribit_options(currency):
 """Return separate, expiry-specific Deribit profiles for the public BTC/ETH option chain."""
 try:
  instruments=get("https://www.deribit.com/api/v2/public/get_instruments",{"currency":currency,"kind":"option","expired":"false"}).json().get("result",[])
  idx=get("https://www.deribit.com/api/v2/public/get_index_price",{"index_name":currency.lower()+"_usd"}).json().get("result",{}).get("index_price")
  summaries=get("https://www.deribit.com/api/v2/public/get_book_summary_by_currency",{"currency":currency,"kind":"option"}).json().get("result",[])
  if idx is None or not summaries:return None
  idx=float(idx);by_name={str(x.get("instrument_name")):x for x in summaries}
  now=datetime.now(timezone.utc);groups={}
  for ins in instruments:
   name=str(ins.get("instrument_name") or "");exp=ins.get("expiration_timestamp")
   if not name or not exp:continue
   exp_ts=int(float(exp));d=datetime.fromtimestamp(exp_ts/1000,tz=timezone.utc);days=(d-now).total_seconds()/86400
   if days<0 or days>90:continue
   ss=by_name.get(name,{})
   groups.setdefault(exp_ts,[]).append((d,days,ins,ss))
  if not groups:return None
  # Select genuine individual expirations spread across the term structure. Never pool
  # multiple expirations and label their combined OI as a single maturity.
  ordered=sorted(groups.items(),key=lambda z:z[0])
  bands=((0,1,"0DTE"),(1,3,"1-3D"),(3,7,"3-7D"),(7,14,"1-2W"),(14,21,"2-3W"),(21,30,"3-4W"),(30,45,"1-1.5M"),(45,60,"1.5-2M"),(60,90,"2-3M"))
  chosen=[]
  for lo,hi,label in bands:
   eligible=[(ts,rows) for ts,rows in ordered if lo<=rows[0][1]<hi]
   if not eligible:continue
   target=(lo+hi)/2
   pick=min(eligible,key=lambda z:abs(z[1][0][1]-target))
   if pick[0] not in {x[0] for x in chosen}:chosen.append((pick[0],pick[1],label))
  # Keep an earlier expiration if band edges leave gaps and maintain chronological order.
  if not chosen:
   ts,rows=ordered[0];chosen=[(ts,rows,"NEXT")]
  chosen=sorted(chosen,key=lambda z:z[0])[:12]
  from v7_futures_options import model_futures, positive
  from statistics import median
  profiles=[]
  for _,items,bucket in chosen:
   exp=items[0][0];years=(exp-now).total_seconds()/31536000
   rows=[];forwards=[];observations=[]
   for _,_,ins,snapshot in items:
    typ={"call":"C","put":"P"}.get(ins.get("option_type"))
    strike=ins.get("strike")
    if not typ or not positive(strike) or ins.get("contract_size")!=1:continue
    oi=num(snapshot.get("open_interest"));volume=num(snapshot.get("volume"));iv=num(snapshot.get("mark_iv"))
    bid=num(snapshot.get("bid_price"));ask=num(snapshot.get("ask_price"))
    rows.append(dict(strike=strike,type=typ,openInterest=oi or 0,oiDataAvailable=oi is not None,volume=volume or 0,
        volumeDataAvailable=volume is not None,iv=iv/100 if iv and 0<iv<300 else None,
        bid=bid*idx if bid is not None else None,ask=ask*idx if ask is not None else None))
    f=snapshot.get("underlying_price")
    if positive(f):forwards.append(f)
    t=snapshot.get("creation_timestamp")
    if positive(t):observations.append(t)
   if not rows:continue
   p=_option_summary(rows,idx,exp,valuation_time=now,reprice=False)
   p.update(bucket=bucket,expirationAt=exp.isoformat(),expirationPrecision="provider_timestamp",
       contractCode=currency+"-inverse",spot=idx,source="Deribit public options",
       gexCurrency="USD",gexUnit="USD per 1% underlying move",
       dataStatus="OBSERVED OI + MODELED USD EXPOSURE",
       modelScope="Opciones inversas Deribit · OI en "+currency+" · volumen rodante de 24 h",
       chainQuality={"receivedContracts":len(rows),"distinctStrikes":len({r["strike"] for r in rows}),
           "validProviderIvContracts":sum(r["iv"] is not None for r in rows),
           "validBidAskContracts":sum(r["bid"] is not None and r["ask"] is not None and 0<r["bid"]<=r["ask"] for r in rows)})
   p.pop("topGexStrikes",None)
   for field in ("gammaPositive","gammaNegative","gammaNet","gammaTotal","gammaFlip","zeroGamma","callWall","putWall"):
    p[field]=None
   p["gammaFlipStatus"]="Forward de la misma expiración o sincronización insuficiente"
   if observations:
    p["observedAt"]=datetime.fromtimestamp(max(observations)/1000,tz=timezone.utc).isoformat()
   fwd=median(forwards) if forwards else None
   sync=bool(observations) and max(observations)-min(observations)<=60_000
   if fwd and sync and .8<fwd/idx<1.2 and max(forwards)-min(forwards)<=.001*fwd:
    # Deribit IV uses F and the coin-premium is converted using X.
    # F = X * carry, D = X/F. Under fixed carry, GEX_F == GEX_X.
    modeled_rows=[{**r,"openInterest":r["openInterest"] if r["oiDataAvailable"] else None} for r in rows]
    priced,modeled=model_futures(modeled_rows,fwd,years,idx/fwd,1,complete=all(r["oiDataAvailable"] for r in rows))
    p.update(modeled)
    to_index=idx/fwd
    for field in ("gammaFlip","zeroGamma"):
     if p.get(field) is not None:p[field]*=to_index
    if p.get("gammaFlipRoots"):
     p["gammaFlipRoots"]=[x*to_index for x in p["gammaFlipRoots"]]
    if p.get("gammaFlipSensitivity"):
     p["gammaFlipSensitivity"]={k:[x*to_index for x in vals] for k,vals in p["gammaFlipSensitivity"].items()}
    if p.get("gammaScenario"):
     p["gammaScenario"]=[{**r,"price":r["price"]*to_index} for r in p["gammaScenario"]]
    if p.get("gammaFlipModel"):
     p["gammaFlipModel"].update(priceBasis="USD index with fixed forward/index ratio",
          method="Deribit inverse options · USD Black-76 equivalent, fixed forward/index ratio")
    parts={}
    exposures={}
    for r in priced:
     exposure=None if r["openInterest"] is None or (r["openInterest"]>0 and r["gamma"] is None) else (
       (1 if r["type"]=="C" else -1)*r["openInterest"]*(r["gamma"] or 0)*fwd*fwd*.01)
     parts.setdefault(r["strike"],[]).append(exposure)
     if exposure is not None:exposures[r["strike"],r["type"]]=exposure
    for bar in p["strikeMap"]:
     group=parts[bar["strike"]]
     bar["gex"]=sum(group) if all(x is not None for x in group) else None
    if p.get("gammaNet") is not None:
     p.update(gammaPositive=sum(max(0,x) for x in exposures.values()),
         gammaNegative=sum(min(0,x) for x in exposures.values()),gammaTotal=p["gammaNet"])
   _option_observed_fields(p,rows)
   profiles.append(p)
  if not profiles:return None
  return {"ticker":currency,"instrumentCode":currency,"name":currency+" Options · Deribit","family":"Cripto",
          "spot":idx,"profiles":profiles,"asOf":now.isoformat(),"timestampConvention":"Captura del índice y libro de Deribit; consultas separadas.","source":"Deribit public options","sourceUrl":"https://www.deribit.com/options",
          "method":"Per-expiry Deribit public options. ATM IV is estimated from the closest call/put IV for each exact expiry; GEX/Max Pain/Gamma Flip are modeled from public OI/Greeks, not dealer inventory."}
 except Exception as e:
  print("DERIBIT OPTIONS",currency,type(e).__name__,str(e)[:180]);return None


def _farside_num(v):
 try:
  s=str(v or "").strip().replace(",","")
  if s in ("","-","—"):return None
  if s.startswith("(") and s.endswith(")"):return -float(s[1:-1])
  return float(re.sub(r"[^0-9.+-]","",s))
 except Exception:return None

def _crypto_spot_etf_flows(asset="BTC"):
 """Extract verified daily net totals from Farside's public US$ million tables."""
 symbol=str(asset).upper()
 slug="bitcoin-etf-flow-all-data" if symbol=="BTC" else "ethereum-etf-flow-all-data"
 url=f"https://farside.co.uk/{slug}/"
 try:
  html=get(url,h={"Accept":"text/html,application/xhtml+xml","User-Agent":"Mozilla/5.0 (compatible; MacroTerminal/6.0; public market-data research)"}).text
  soup=BeautifulSoup(html,"html.parser")
  table=None
  for tbl in soup.find_all("table"):
   head=" ".join(" ".join(c.stripped_strings) for tr in tbl.find_all("tr")[:8] for c in tr.find_all(["th","td"])).lower()
   if "total" in head and (("ibit" in head) if symbol=="BTC" else ("etha" in head or "ethereum" in head)):
    table=tbl;break
  if table is None:
   print("FARSIDE ETF",symbol,"NO_TABLE","Total / instrument header not found")
   return None
  records={}
  for tr in table.find_all("tr"):
   cells=[re.sub(r"\s+"," "," ".join(td.stripped_strings)).strip() for td in tr.find_all(["th","td"])]
   if len(cells)<3:continue
   iso=None
   for fmt in ("%d %b %Y","%d %B %Y","%Y-%m-%d","%d/%m/%Y"):
    try:
     iso=datetime.strptime(cells[0],fmt).date().isoformat()
     break
    except ValueError:pass
   if not iso:continue
   total=_farside_num(cells[-1])
   if total is None:continue  # Missing is not zero; retain real published 0.0.
   records[iso]={"date":iso,"netFlowUsdM":total}
  rows=[records[k] for k in sorted(records)]
  if not rows:
   print("FARSIDE ETF",symbol,"NO_ROWS","No dated published total parsed")
   return None
  vals=[x["netFlowUsdM"] for x in rows]
  return {"provider":"Farside Investors","source":f"U.S. spot {symbol} ETF flows; all issuers",
          "sourceUrl":url,"asOf":rows[-1]["date"],"netFlowUsdM":vals[-1],
          "netFlow1d":vals[-1],"netFlow5d":round(sum(vals[-5:]),2),
          "netFlow21d":round(sum(vals[-21:]),2),"history":rows[-90:],
          "unit":"USD million","dataStatus":"PUBLIC / DELAYED · Farside daily totals",
          "note":f"Daily flows from Farside Total column; negative values are outflows, not price changes. Last date {rows[-1]['date']}."}
 except Exception as e:
  print("FARSIDE ETF",symbol,type(e).__name__,str(e)[:180])
  return None

def _bitcoin_etf_flows():
 return _crypto_spot_etf_flows("BTC")

def _cme_walk(obj):
 if isinstance(obj,dict):
  yield obj
  for v in obj.values():yield from _cme_walk(v)
 elif isinstance(obj,list):
  for v in obj:yield from _cme_walk(v)

def _cme_float(d,*keys):
 for k in keys:
  if d.get(k) not in (None,""):
   v=_farside_num(d.get(k))
   if v is not None:return v
 return None

def _cme_product_id():
 try:
  j=get("https://www.cmegroup.com/CmeWS/mvc/ProductSlate/V2/List",{"pageNumber":"1","sortAsc":"false","sortField":"rank","searchString":"BTC","pageSize":"10"}).json()
  candidates=[]
  for d in _cme_walk(j):
   vals=" ".join(str(d.get(k,"")) for k in ("globex","symbol","code","name","description","productName","productCode")).upper()
   pid=d.get("id") or d.get("Id") or d.get("productId") or d.get("ProductId")
   if pid is not None and ("BTC" in vals or "BITCOIN" in vals):candidates.append((str(pid),vals))
  if not candidates:return None
  candidates.sort(key=lambda x:(0 if "FUTURE" in x[1] else 1,0 if "BTC" in x[1] else 1))
  return candidates[0][0]
 except Exception as e:
  print("CME PRODUCT",type(e).__name__,str(e)[:160]);return None

def _cme_parse_date(v):
 if v in (None,""):return None
 s=str(v).strip()
 for fmt in ("%Y-%m-%d","%m/%d/%Y","%m/%d/%y","%Y%m%d","%d/%m/%Y"):
  try:return datetime.strptime(s[:10],fmt).replace(tzinfo=timezone.utc)
  except Exception:pass
 m=re.search(r"(\d{4})[-/]?(\d{2})[-/]?(\d{2})",s)
 if m:
  try:return datetime(int(m.group(1)),int(m.group(2)),int(m.group(3)),tzinfo=timezone.utc)
  except Exception:pass
 return None

def _cme_expirations(product_id):
 try:
  arr=get(f"https://www.cmegroup.com/CmeWS/mvc/Settlements/Options/TradeDateAndExpirations/{product_id}").json()
  now=datetime.now(timezone.utc);found={}
  for d in _cme_walk(arr):
   date=None;code=None
   for k,v in d.items():
    kl=str(k).lower()
    if "expiration" in kl or kl in ("expiry","expirydate"):
     if isinstance(v,str):
      date=date or _cme_parse_date(v)
      code=code or (v.strip() if len(v.strip())<=12 else None)
     elif isinstance(v,(int,float)) and v>1e9:
      try:date=date or datetime.fromtimestamp(float(v)/1000 if v>1e11 else float(v),tz=timezone.utc)
      except Exception:pass
    if kl in ("code","expirationcode","monthcode","contractmonth") and v not in (None,""):
     code=code or str(v).strip()
   if date and date>now:found[date.date().isoformat()]=(date,code or date.strftime("%b%y").upper())
  return sorted(found.values(),key=lambda x:x[0])[:3]
 except Exception as e:
  print("CME EXPIRATIONS",type(e).__name__,str(e)[:160]);return []

def _cme_chain(product_id,exp_code):
 try:
  url=f"https://www.cmegroup.com/CmeWS/mvc/Quotes/Option/{product_id}/G/{requests.utils.quote(str(exp_code),safe='')}/ALL"
  j=get(url,{"_":str(int(datetime.now(timezone.utc).timestamp()*1000))}).json()
  quotes=[]
  for d in _cme_walk(j):
   for k,v in d.items():
    if k.lower() in ("optioncontractquotes","quotes","optionquotes") and isinstance(v,list):quotes.extend(v)
  rows=[]
  for x in quotes:
   if not isinstance(x,dict):continue
   K=_cme_float(x,"strikePrice","strike","strike_price","exercisePrice","exercise_price")
   if K is None:continue
   oi=_cme_float(x,"openInterest","open_interest","oi") or 0
   vol=_cme_float(x,"volume","tradeVolume","volumeValue") or 0
   iv=_cme_float(x,"impliedVolatility","iv","markIV","markIv") or 0
   typ=str(x.get("optionType") or x.get("type") or x.get("putCall") or x.get("callPut") or "").upper()
   typ="C" if "CALL" in typ or typ=="C" else "P" if "PUT" in typ or typ=="P" else ""
   if not typ:continue
   if iv>3:iv/=100.0
   rows.append({"strike":K,"openInterest":oi,"volume":vol,"iv":iv,"type":typ})
  return rows
 except Exception as e:
  print("CME CHAIN",exp_code,type(e).__name__,str(e)[:160]);return []

def _cme_btc_option_layer():
 try:
  pid=_cme_product_id()
  if not pid:return None
  exps=_cme_expirations(pid)
  if not exps:return None
  profiles=[];spot=None
  for d,code in exps:
   rows=_cme_chain(pid,code)
   if not rows:continue
   strikes=[x["strike"] for x in rows]
   if spot is None and strikes:
    # CME endpoint is a futures-options chain; use the central listed strike only as fallback.
    ss=sorted(set(strikes));spot=ss[len(ss)//2]
   p=_option_summary(rows,float(spot),d)
   p["bucket"]="CME · "+("NEXT" if not profiles else "SIGUIENTE")
   p["source"]="CME public option quotes · options on BTC futures"
   p["sourceUrl"]="https://www.cmegroup.com/markets/cryptocurrencies/bitcoin/bitcoin.contractSpecs.options.html"
   profiles.append(p)
  if not profiles:return None
  return {"ticker":"BTC-CME","name":"Bitcoin Options · CME futures","spot":float(spot),"profiles":profiles,
          "source":"CME public option quotes","sourceUrl":"https://www.cmegroup.com/markets/cryptocurrencies/bitcoin/bitcoin.contractSpecs.options.html",
          "status":"REAL / DELAYED · CME public chain",
          "method":"Opciones sobre futuros de Bitcoin; Max Pain y paredes usan OI público, GEX/Greeks son modelos."}
 except Exception as e:
  print("CME BTC OPTIONS",type(e).__name__,str(e)[:180]);return None

OPTION_CATALOG=[
 {"family":"S&P 500","code":"SPX","label":"S&P 500 Index","kind":"index","yahoo":"^GSPC","source":"Yahoo Finance · índice de referencia","sourceUrl":"https://finance.yahoo.com/quote/%5EGSPC/"},
 {"family":"S&P 500","code":"SPY","label":"SPDR S&P 500 ETF","kind":"etf","yahoo":"SPY","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/SPY/"},
 {"family":"Nasdaq-100","code":"NDX","label":"Nasdaq-100 Index","kind":"index","yahoo":"^NDX","source":"Nasdaq · índice de referencia","sourceUrl":"https://www.nasdaq.com/market-activity/index/ndx"},
 {"family":"Nasdaq-100","code":"QQQ","label":"Invesco QQQ ETF","kind":"etf","yahoo":"QQQ","source":"Yahoo Finance · Nasdaq","sourceUrl":"https://finance.yahoo.com/quote/QQQ/"},
 {"family":"Dow Jones","code":"DJX","label":"Dow Jones Index Options","kind":"index_option","yahoo":"^DJI","source":"Cboe · DJX index options","sourceUrl":"https://www.cboe.com/tradable_products/dow_jones/djia_index_options/"},
 {"family":"Dow Jones","code":"DIA","label":"SPDR Dow Jones ETF","kind":"etf","yahoo":"DIA","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/DIA/"},
 {"family":"Russell 2000","code":"RUT","label":"Russell 2000 Index","kind":"index","yahoo":"^RUT","source":"Yahoo Finance · índice de referencia","sourceUrl":"https://finance.yahoo.com/quote/%5ERUT/"},
 {"family":"Russell 2000","code":"IWM","label":"iShares Russell 2000 ETF","kind":"etf","yahoo":"IWM","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/IWM/"},
 {"family":"DAX","code":"DAX","label":"DAX Index","kind":"index","yahoo":"^GDAXI","source":"Deutsche Börse / Yahoo Finance · índice","sourceUrl":"https://finance.yahoo.com/quote/%5EGDAXI/"},
 {"family":"DAX","code":"EXS1","label":"iShares Core DAX UCITS ETF · Eurex","kind":"etf","yahoo":"EXS1.DE","source":"Eurex · EXS1","sourceUrl":"https://www.eurex.com/ex-en/markets/etf-etc/eqt-idx-etfs/iShares-Core-DAX-UCITS-DE-Options-944928"},
 {"family":"DAX","code":"EWG","label":"iShares MSCI Germany ETF · proxy Alemania","kind":"etf","yahoo":"EWG","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/EWG/"},
 {"family":"EURO STOXX 50","code":"SX5E","label":"EURO STOXX 50 Index","kind":"index","yahoo":"^STOXX50E","source":"Yahoo Finance · índice de referencia","sourceUrl":"https://finance.yahoo.com/quote/%5ESTOXX50E/"},
 {"family":"EURO STOXX 50","code":"EUN2","label":"iShares Core EURO STOXX 50 UCITS ETF · Eurex","kind":"etf","yahoo":"EUN2.DE","source":"Eurex · EUN2","sourceUrl":"https://www.eurex.com/ex-en/markets/etf-etc/eqt-idx-etfs/iShares-Core-EURO-STOXX-50-UCITS-Options-944948"},
 {"family":"EURO STOXX 50","code":"FEZ","label":"SPDR EURO STOXX 50 ETF","kind":"etf","yahoo":"FEZ","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/FEZ/"},
 {"family":"STOXX Europe 600","code":"SXXP","label":"STOXX Europe 600 Index","kind":"index","yahoo":"^STOXX","source":"Yahoo Finance · índice de referencia","sourceUrl":"https://finance.yahoo.com/quote/%5ESTOXX/"},
 {"family":"STOXX Europe 600","code":"EXSA","label":"iShares STOXX Europe 600 UCITS ETF (DE)","kind":"etf","yahoo":"EXSA.DE","source":"Yahoo Finance · Xetra","sourceUrl":"https://finance.yahoo.com/quote/EXSA.DE/"},
 {"family":"Gold","code":"GLD","label":"SPDR Gold Shares ETF","kind":"etf","yahoo":"GLD","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/GLD/"},
 {"family":"Gold","code":"IAU","label":"iShares Gold Trust ETF","kind":"etf","yahoo":"IAU","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/IAU/"},
 {"family":"Silver","code":"SLV","label":"iShares Silver Trust ETF","kind":"etf","yahoo":"SLV","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/SLV/"},
 {"family":"WTI","code":"USO","label":"United States Oil Fund ETF","kind":"etf","yahoo":"USO","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/USO/"},
 {"family":"Brent","code":"BNO","label":"United States Brent Oil Fund ETF","kind":"etf","yahoo":"BNO","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/BNO/"},
 {"family":"Volatilidad","code":"VIX","label":"Cboe Volatility Index","kind":"index","yahoo":"^VIX","source":"Cboe · índice de volatilidad","sourceUrl":"https://www.cboe.com/tradable_products/vix/"},
 {"family":"Cripto","code":"IBIT","label":"iShares Bitcoin Trust ETF","kind":"etf","yahoo":"IBIT","source":"Yahoo Finance · Nasdaq","sourceUrl":"https://finance.yahoo.com/quote/IBIT/"},
 {"family":"Cripto","code":"BTC","label":"Bitcoin","kind":"crypto","yahoo":"BTC-USD","source":"Yahoo Finance · spot proxy","sourceUrl":"https://finance.yahoo.com/quote/BTC-USD/"},
 {"family":"Cripto","code":"ETH","label":"Ethereum","kind":"crypto","yahoo":"ETH-USD","source":"Yahoo Finance · spot proxy","sourceUrl":"https://finance.yahoo.com/quote/ETH-USD/"},
 {"family":"Acciones referencia","code":"AAPL","label":"Apple","kind":"stock","yahoo":"AAPL","source":"Yahoo Finance · Nasdaq","sourceUrl":"https://finance.yahoo.com/quote/AAPL/"},
 {"family":"Acciones referencia","code":"NVDA","label":"NVIDIA","kind":"stock","yahoo":"NVDA","source":"Yahoo Finance · Nasdaq","sourceUrl":"https://finance.yahoo.com/quote/NVDA/"},
 {"family":"Macro · Crédito","code":"HYG","label":"iShares High Yield Corporate Bond ETF","kind":"etf","yahoo":"HYG","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/HYG/"},
 {"family":"Macro · Crédito","code":"LQD","label":"iShares Investment Grade Corporate Bond ETF","kind":"etf","yahoo":"LQD","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/LQD/"},
 {"family":"Macro · Duración","code":"TLT","label":"iShares 20+ Year Treasury Bond ETF","kind":"etf","yahoo":"TLT","source":"Yahoo Finance · Nasdaq","sourceUrl":"https://finance.yahoo.com/quote/TLT/"},
 {"family":"Macro · Duración","code":"SGOV","label":"iShares 0-3 Month Treasury Bond ETF","kind":"etf","yahoo":"SGOV","source":"Yahoo Finance · NYSE Arca","sourceUrl":"https://finance.yahoo.com/quote/SGOV/"}
]

from v7_eurex import futures_catalog
OPTION_CATALOG.extend(futures_catalog())


def _latest_yahoo_quote(sym):
 try:
  r=chart(sym)
  if not r:return None
  ts=r.get("timestamp") or [];q=(r.get("indicators",{}).get("quote") or [{}])[0].get("close") or []
  vals=[(t,v) for t,v in zip(ts,q) if v is not None]
  if not vals:return None
  t,v=vals[-1]
  dt=datetime.fromtimestamp(float(t),tz=timezone.utc)
  prev=vals[-2][1] if len(vals)>1 else None
  return {"last":float(v),"previousClose":float(prev) if prev is not None else None,
          "change1d":(float(v)/float(prev)-1)*100 if prev not in (None,0) else None,
          "asOf":dt.isoformat(),"date":dt.date().isoformat(),"delayNote":"Último cierre disponible desde Yahoo Finance; puede estar retrasado fuera de sesión."}
 except Exception as e:
  print("REFERENCE QUOTE",sym,type(e).__name__,str(e)[:120]);return None

def _barchart_option_overview(sym):
 try:
  html=get("https://www.barchart.com/stocks/quotes/"+requests.utils.quote(sym,safe="")+"/overview").text
  text=" ".join(BeautifulSoup(html,"html.parser").stripped_strings)
  pats={
   "iv":"Implied Volatility\\s+([0-9.]+)%",
   "ivPercentile":"IV Percentile\\s+([0-9.]+)%",
   "ivRank":"IV Rank\\s+([0-9.]+)%",
   "ivHigh":"IV High\\s+([0-9.]+)%",
   "ivLow":"IV Low\\s+([0-9.]+)%",
   "putCallVol":"Put/Call Vol Ratio\\s+([0-9.]+)",
   "putCallOi":"Put/Call OI Ratio\\s+([0-9.]+)",
   "expectedMove":"Expected Move \\(DTE [0-9]+\\)\\s+([0-9.]+)",
   "expectedMovePct":"Expected Move \\(DTE [0-9]+\\)\\s+[0-9.]+ \\(([0-9.]+)%\\)"
  }
  out={}
  for k,p in pats.items():
   m=re.search(p,text,re.I)
   if(m):out[k]=float(m.group(1))
  if not out:return None
  out["source"]="Barchart · Options Overview";out["sourceUrl"]="https://www.barchart.com/stocks/quotes/"+sym+"/overview";out["dataStatus"]="REAL / DELAYED · Barchart";out["asOf"]="Último snapshot visible de Barchart"
  return out
 except Exception as e:
  print("BARCHART OPTIONS",sym,type(e).__name__,str(e)[:140]);return None

def _eurex_snapshot(entry):
 try:
  html=get(entry["eurex"]).text
  text=" ".join(BeautifulSoup(html,"html.parser").stripped_strings)
  out={"source":entry["source"],"sourceUrl":entry["sourceUrl"],"dataStatus":"REAL / DELAYED · Eurex","asOfDate":None}
  m=re.search(r"Trading Date\s+(\d{2}/\d{2}/\d{4})",text)
  if m:out["asOfDate"]=m.group(1)
  for key,label in (("volume","Volume"),("openInterest","Open Interest"),("putCallRatio","Put/Call ratio"),("underlyingClose","Underlying closing price")):
   m=re.search(re.escape(label)+r"\\s+([0-9][0-9,]*(?:\\.[0-9]+)?)",text,re.I)
   if m:
    v=_farside_num(m.group(1))
    if v is not None:out[key]=v
  rows=[]
  rgx=re.compile(r"(W|M|E|Q|S|Y)\\s+(\\d{2}/\\d{2}/\\d{4})\\s+([0-9,]+)\\s+([0-9,]+)\\s+([0-9,]+)\\s+([0-9,]+)\\s+([0-9.]+|n/a)",re.I)
  for m in rgx.finditer(text):
   rows.append({"type":m.group(1),"date":m.group(2),"callVolume":_farside_num(m.group(3)),"callOI":_farside_num(m.group(4)),"putVolume":_farside_num(m.group(5)),"putOI":_farside_num(m.group(6)),"putCall":_farside_num(m.group(7))})
  if rows:out["expiryStats"]=rows[:12]
  return out if len(out)>3 else None
 except Exception as e:
  print("EUREX SNAPSHOT",entry.get("code"),type(e).__name__,str(e)[:140]);return None

def _option_reference_entry(entry):
 q=_latest_yahoo_quote(entry["yahoo"]) if entry.get("yahoo") else None
 if not q:return None
 out={**entry,"ticker":entry["code"],"name":entry["label"],"referenceOnly":True,"spot":q["last"],"quote":q,"source":entry["source"],"sourceUrl":entry["sourceUrl"],
      "dataStatus":"REAL / DELAYED · último dato disponible","asOf":q["asOf"],"method":"Referencia de precio; la cadena de opciones no está disponible públicamente en esta capa."}
 if entry["code"] in ("SPY","QQQ","DIA","IWM","EWG","FEZ","GLD","IAU","USO","BNO","AAPL","NVDA","HYG","LQD","TLT"):
  stats=_barchart_option_overview(entry["code"])
  if stats:out["stats"]=stats
 return out

def update_options(feed):
 global _MASSIVE_PAUSE
 _MASSIVE_PAUSE=False
 previous=feed.get("options",{}) if isinstance(feed.get("options"),dict) else {}
 old_by={m.get("ticker"):m for m in previous.get("markets",[]) if isinstance(m,dict) and m.get("ticker")}
 chain_targets=("SPX","SPY","NDX","QQQ","DJX","DIA","RUT","IWM","EWG","FEZ","GLD","IAU","SLV","USO","BNO","VIX","AAPL","NVDA","HYG","LQD","TLT","SGOV","IBIT")
 from v7_option_sources import needs_fallback, select_chains, spx_aggregate
 day=datetime.now(timezone.utc).date()
 _OPTIONS_PROVIDER_ERRORS.clear()
 detailed={}
 for sym in chain_targets:
  massive=_massive_option_chain(sym)
  # Cboe's public quote dashboard prohibits automated extraction.
  yahoo=opt(sym) if needs_fallback(massive,day) else None
  selected=select_chains([massive,yahoo],old_by.get(sym),day)
  if selected:detailed[sym]=selected

 out=[]
 for entry in OPTION_CATALOG:
  code=entry["code"]
  x=detailed.get(code)
  if x:
   stats=_barchart_option_overview(code)
   if stats:
    x["stats"]=stats
    p0=(x.get("profiles") or [{}])[0]
    for k in ("ivRank","ivPercentile","iv","putCallVol","putCallOi","expectedMove","expectedMovePct"):
     if os.getenv('MACRO_V7')=='1' and k not in ('ivRank','ivPercentile'):continue
     if stats.get(k) is not None:p0[k]=stats[k]
   x["family"]=entry["family"];x["instrumentCode"]=code;x["instrumentKind"]=entry["kind"]
   x["sourceDate"]=x.get("asOf")
   out.append(x);continue
  if entry.get("eurex"):
   ex=_eurex_snapshot(entry)
   if ex:
    q=ex.get("underlyingClose")
    out.append({**entry,"ticker":code,"name":entry["label"],"referenceOnly":True,"spot":q,
                "quote":ex,"stats":ex,"dataStatus":ex.get("dataStatus"),"asOf":ex.get("asOfDate"),
                "method":"Eurex: último snapshot público disponible. Sin cadena de strikes no se inventan Max Pain/GEX."})
    continue
  if entry.get("yahoo"):
   ref=_option_reference_entry(entry)
   if ref:out.append(ref)

 # Crypto options: Deribit is primary; CME is a separate layer, never merged into Deribit metrics.
 for ccy in ("BTC","ETH"):
  try:
   # ETF spot flows are independent of the Deribit options chain. A failed
   # Deribit request must never hide an otherwise verified Farside daily total.
   cached_flows=feed.get("cryptoSentiment",{}).get("spotEtfFlows",{}).get(ccy)
   last_flows=old_by.get(ccy,{}).get("layers",{}).get("spotEtfFlows")
   flows=(cached_flows or last_flows) if os.getenv("MACRO_V7")=="1" else (
     _crypto_spot_etf_flows(ccy) or cached_flows or last_flows)
   der=_deribit_options(ccy)
   if der:
    crypto=dict(der);crypto["ticker"]=ccy;crypto["instrumentCode"]=ccy;crypto["family"]="Cripto";crypto["referenceOnly"]=False
    crypto["dataStatus"]="REAL / DELAYED · Deribit public options"
    crypto["method"]="Deribit public options. GEX/Gamma Flip are modeled from public OI/Greeks; CME and ETF layers remain separate."
    crypto["cryptoPerspective"]=True
    crypto["layers"]={"deribit":der,"spotEtfFlows":flows}
    if ccy=="BTC":
     crypto["btcPerspective"]=True
     crypto["layers"]["cme"]=_cme_btc_option_layer()
    out=[m for m in out if m.get("ticker")!=ccy];out.append(crypto)
   elif flows:
    out=[m for m in out if m.get("ticker")!=ccy]
    out.append({"ticker":ccy,"instrumentCode":ccy,"name":ccy,"family":"Cripto",
      "referenceOnly":True,"profiles":[],"cryptoPerspective":True,
      "layers":{"spotEtfFlows":flows},"dataStatus":"ETF FLOWS AVAILABLE · Deribit chain unavailable",
      "method":"Farside daily ETF flows are independently verified. No options-chain values are imputed."})
  except Exception as e:print("CRYPTO OPTIONS",ccy,type(e).__name__,str(e)[:160])

 present={str(x.get("ticker") or x.get("instrumentCode") or "").upper() for x in out}
 for entry in OPTION_CATALOG:
  code=str(entry.get("code") or "").upper()
  if code and code not in present:
   ref={"ticker":code,"instrumentCode":code,"name":entry.get("label",code),"family":entry.get("family","Referencia"),"chainProxy":entry.get("chainProxy"),
        "instrumentKind":entry.get("kind"),"referenceOnly":True,"profiles":[],"spot":None,"asOf":None,
        "source":entry.get("source","Referencia pública"),"sourceUrl":entry.get("sourceUrl"),
        "dataStatus":"UNAVAILABLE · activo conservado en selector",
        "method":"No se ha recibido una cotización ni cadena válida en esta actualización. El activo permanece seleccionable; no se inventan precios ni métricas por strike."}
   if code in ("SPY","QQQ","DIA","IWM","EWG","FEZ","GLD","IAU","USO","BNO","AAPL","NVDA","HYG","LQD","TLT","SGOV","IBIT"):
    try:
     st=_barchart_option_overview(code)
     if st:ref["stats"]=st
    except Exception as e:print("BARCHART REFERENCE",code,type(e).__name__,str(e)[:100])
   out.append(ref);present.add(code)
 # An aggregate provider result remains a separate scope even with a valid chain.
 sf=feed.get("squawkFlow",{})
 spx=next((m for m in out if m.get("ticker")=="SPX"),None)
 if spx is not None:
  current_aggregate=spx_aggregate(sf.get("spxGex")) if isinstance(sf,dict) else None
  previous_aggregate=old_by.get("SPX",{}).get("aggregateExposure")
  if current_aggregate and (not previous_aggregate or
     str(current_aggregate["observedAt"])>=str(previous_aggregate["observedAt"])):
   spx["aggregateExposure"]=current_aggregate
  elif previous_aggregate:
   spx["aggregateExposure"]={**previous_aggregate,"retained":True}
 from v7_option_retention import retain_chains
 out=retain_chains(out,list(old_by.values()))

 flow=feed.get("squawkFlow",{}) if isinstance(feed.get("squawkFlow"),dict) else {}
 flow_data=flow.get("unusualOptions",{}).get("data") if isinstance(flow.get("unusualOptions"),dict) else []
 flow_data=flow_data[:30] if isinstance(flow_data,list) else []

 hist=dict(previous.get("history") or {});stamp=datetime.now(timezone.utc).isoformat()
 for m in out:
  if m.get("referenceOnly") or m.get('retainedChain'):continue
  p=(m.get("profiles") or [{}])[0];arr=hist.get(m.get("ticker"),[])
  snap={"asOf":stamp,"expiration":m.get("expiration") or p.get("expiration"),"spot":m.get("spot"),
        "gammaNet":p.get("gammaNet"),"gammaFlip":p.get("gammaFlip"),"maxPain":p.get("maxPain"),
        "callWall":p.get("callWallOi") or p.get("callWall"),"putWall":p.get("putWallOi") or p.get("putWall"),
        "ivAtm":p.get("ivAtm"),"expectedMove":p.get("expectedMove"),"riskReversal25d":p.get("riskReversal25d")}
  arr=[h for h in arr if not (h.get("expiration")==snap.get("expiration") and h.get("asOf","")[:10]==stamp[:10])]
  arr.append(snap);hist[m.get("ticker")]=arr[-180:]

 feed["options"]={
  "updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),
  "markets":out,"history":hist,"flow":flow_data,
  "optionsStats":feed.get("optionsStats") if isinstance(feed.get("optionsStats"),dict) else {},
  "catalog":OPTION_CATALOG,
  "providerStatus":{"profileMarkets":sum(bool(m.get('profiles')) and not m.get('referenceOnly') for m in out),
                    "partialChainMarkets":sum(bool(m.get('profiles')) and 'Yahoo Finance public option chain' in str(m.get('source') or '') for m in out),
                    "referenceOnlyMarkets":sum(not m.get('profiles') or bool(m.get('referenceOnly')) for m in out),
                    "retainedMarkets":sum(bool(m.get('retainedChain')) for m in out),
                    "errors":list(_OPTIONS_PROVIDER_ERRORS)},
  "source":"Massive full-chain snapshots + Barchart + Deribit/CME + Yahoo fallback; Cboe public chain automation disabled",
  "sourceStatus":"REAL / DELAYED · multi-source",
  "publication":"Massive y Yahoo conservan sus perfiles por separado. SquawkFlow publica un modelo agregado de SPX. Barchart complementa IV rank/percentile y Deribit aporta cadenas propias BTC/ETH.",
  "note":"No se rellenan métricas inexistentes. Reference-only instruments muestran precio/fecha y explican por qué no hay cadena. Max Pain/GEX/Gamma Flip/DEX son cálculos sobre snapshots públicos y no observación directa del libro de dealers."
 }
def _update_dark_pools_finra(feed):
    token=finra_access_token()
    if not token:return
    auth={"Authorization":"Bearer "+token,"Content-Type":"application/json","Accept":"application/json","Data-API-Version":"1"}
    try:
        part=post("https://api.finra.org/partitions/group/otcmarket/name/weeklySummary",{},auth).json()
        vals=[]
        for x in part.get("availablePartitions",[]) if isinstance(part,dict) else []:
            p=(x.get("partitions") or []) if isinstance(x,dict) else []
            vals += [str(v)[:10] for v in p]
        weeks=sorted(set(v for v in vals if re.match(r"^20\d\d-\d\d-\d\d$",v)),reverse=True)[:8]
    except Exception as e:
        print("FINRA PARTITIONS",type(e).__name__,str(e)[:160]); weeks=[]
    if not weeks:
        # Fallback: recent Mondays, because FINRA requires weekStartDate to be a Monday.
        today=datetime.now(timezone.utc).date()
        monday=today-timedelta(days=today.weekday())
        weeks=[str(monday-timedelta(days=7*i)) for i in range(8)]
    symbols=("SPY","QQQ","GLD","USO","AAPL","NVDA","HYG")
    out=[]; old=feed.get("darkPools",{}) if isinstance(feed.get("darkPools"),dict) else {}; old_hist=dict(old.get("history") or {})
    for sym in symbols:
        found=None
        for week in weeks:
            try:
                payload={"limit":1000,"fields":["issueSymbolIdentifier","issueName","MPID","marketParticipantName","weekStartDate","summaryStartDate","initialPublishedDate","lastReportedDate","lastUpdateDate","totalWeeklyTradeCount","totalWeeklyShareQuantity","tierIdentifier","summaryTypeCode"],
                         "compareFilters":[
                           {"compareType":"equal","fieldName":"tierIdentifier","fieldValue":"T1"},
                           {"compareType":"equal","fieldName":"weekStartDate","fieldValue":week},
                           {"compareType":"equal","fieldName":"summaryTypeCode","fieldValue":"ATS_W_SMBL"},
                           {"compareType":"equal","fieldName":"issueSymbolIdentifier","fieldValue":sym}]}
                ats=post("https://api.finra.org/data/group/otcmarket/name/weeklySummary",payload,auth).json()
                payload["compareFilters"][2]["fieldValue"]="OTC_W_SMBL"
                otc=post("https://api.finra.org/data/group/otcmarket/name/weeklySummary",payload,auth).json()
                ats=ats if isinstance(ats,list) else []; otc=otc if isinstance(otc,list) else []
                if not ats and not otc: continue
                rows=ats+otc
                found={"symbol":sym,"weekStart":week,
                       "initialPublishedDate":max([str(x.get("initialPublishedDate") or "") for x in rows])[:10],
                       "lastReportedDate":max([str(x.get("lastReportedDate") or "") for x in rows])[:10],
                       "lastUpdateDate":max([str(x.get("lastUpdateDate") or "") for x in rows])[:10],
                       "atsShares":sum(float(x.get("totalWeeklyShareQuantity") or 0) for x in ats),
                       "otcShares":sum(float(x.get("totalWeeklyShareQuantity") or 0) for x in otc),
                       "atsTrades":sum(float(x.get("totalWeeklyTradeCount") or 0) for x in ats),
                       "otcTrades":sum(float(x.get("totalWeeklyTradeCount") or 0) for x in otc)}
                found["totalOffExchange"]=found["atsShares"]+found["otcShares"]
                found["avgSharesPerTrade"]=found["totalOffExchange"]/max(found["atsTrades"]+found["otcTrades"],1)
                found["lagLabel"]="FINRA · T1 · publicación con retraso"
                found["note"]="ATS + OTC agregado. No identifica comprador/vendedor ni demuestra acumulación por precio."
                break
            except Exception as e:
                print("FINRA",sym,week,type(e).__name__,str(e)[:120])
        if found:
            hist=[]
            for h in old_hist.get(sym,[]):
                if isinstance(h,dict) and h.get("weekStart")!=found["weekStart"]:
                    hist.append({k:v for k,v in h.items() if k!="history"})
            snapshot={k:v for k,v in found.items() if k not in ("history","zScore")}
            hist.append(snapshot)
            hist=sorted(hist,key=lambda x:x.get("weekStart",""))[-12:]
            vals=[h.get("totalOffExchange") for h in hist if h.get("totalOffExchange") is not None]
            found["zScore"]=zscore(vals,found["totalOffExchange"])
            found["history"]=[{k:v for k,v in h.items() if k!="history"} for h in hist]
            old_hist[sym]=found["history"]
            out.append(found)
    if out:
        feed["darkPools"]={"updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),"markets":out,"history":old_hist,
                           "source":"FINRA OTC Transparency","sourceUrl":"https://www.finra.org/filing-reporting/otc-transparency",
                           "method":"Weekly Summary production dataset · rolling 12 months; se consulta la partición semanal más reciente disponible.","coverage":"T1 · ATS_W_SMBL + OTC_W_SMBL",
                           "dataStatus":"REAL AGGREGATED FINRA DATA · DELAYED"}


def update_dark_pools(feed):
    """Prefer official FINRA weekly ATS/OTC data; if unavailable, publish clearly labelled public daily off-exchange aggregates."""
    before=feed.get("darkPools",{}) if isinstance(feed.get("darkPools"),dict) else {}
    try:
        _update_dark_pools_finra(feed)
    except Exception as e:
        print("FINRA DARK POOLS WRAPPER",type(e).__name__,str(e)[:140])
    current=feed.get("darkPools",{}) if isinstance(feed.get("darkPools"),dict) else {}
    current_age=None
    try:
        current_dt=datetime.strptime(str(current.get("updated") or "" ),"%d/%m/%Y %H:%M UTC").replace(tzinfo=timezone.utc)
        current_age=(datetime.now(timezone.utc)-current_dt).total_seconds()/86400
    except Exception:pass
    if current.get("markets") and (current_age is None or current_age<=10):
        return
    if current.get("markets") and current_age is not None and current_age>10:
        print("FINRA snapshot stale; trying clearly labelled public daily off-exchange fallback",round(current_age,1),"days")
    symbols=("SPY","QQQ","GLD","USO","AAPL","NVDA","HYG","IWM","DIA")
    markets=[];history={}
    for sym in symbols:
        try:
            dpx=chart_exchange_offexchange(sym) or {}
            if dpx.get("offExchangePct") is None and not dpx.get("history"):
                old_asset=((feed.get("darkPoolPrints") or {}).get("assets") or {}).get(sym,{})
                dpx=old_asset.get("dailyOffExchange") or {}
            if dpx.get("offExchangePct") is None and not dpx.get("history"):
                continue
            asof=str(dpx.get("asOf") or (dpx.get("history") or [{}])[-1].get("date") or "")
            markets.append({
                "symbol":sym,"totalOffExchange":dpx.get("offExchangeShares"),
                "offExchangePct":dpx.get("offExchangePct"),"offExchange30dPct":dpx.get("offExchange30dPct"),
                "weekStart":asof,"lastReportedDate":asof,"lastUpdateDate":asof,
                "source":dpx.get("source","ChartExchange public exchange-volume page"),
                "dataStatus":"PUBLIC DAILY AGGREGATE · not FINRA weekly ATS/OTC"
            })
            history[sym]=dpx.get("history") or []
        except Exception as e:
            print("DARK POOLS PUBLIC FALLBACK",sym,type(e).__name__,str(e)[:120])
    if markets:
        feed["darkPools"]={
            "updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),
            "markets":markets,"history":history,"finraSnapshot":before if before.get("markets") else None,
            "source":"ChartExchange public exchange-volume page",
            "sourceUrl":"https://chartexchange.com/symbol/nyse-spy/exchange-volume/dark-pool-prints/",
            "method":"Public daily off-exchange aggregates. This fallback is not FINRA's weekly ATS/OTC firm-level dataset and does not identify buyer/seller.",
            "coverage":"Daily off-exchange share/percentage and 30-day average where published",
            "dataStatus":"PUBLIC DAILY AGGREGATE · FINRA weekly feed unavailable"
        }
    elif before.get("markets"):
        # Keep the last valid snapshot instead of replacing it with an empty payload.
        before["dataStatus"]="STALE · last valid off-exchange snapshot retained"
        feed["darkPools"]=before
    else:
        feed["darkPools"]={"updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),"markets":[],"history":{},
            "source":"FINRA / public off-exchange fallback","dataStatus":"UNAVAILABLE · no verified aggregate returned"}

def update_dark_flow_radar(feed):
 try:
  html=get("https://squawkflow.com/dark-pool-flow").text
  soup=BeautifulSoup(html,"html.parser")
  text=" ".join(soup.stripped_strings)
  def rx(pattern):
   m=re.search(pattern,text,re.I|re.S);return m.group(1).strip() if m else None
  tracked=rx(r"TRACKED NOTIONAL\s+\$([0-9.,]+[KMB]?)")
  largest=rx(r"LARGEST MODELED\s+\$([0-9.,]+[KMB]?)")
  buy=rx(r"BUY-SIDE ESTIMATE\s+([0-9]+(?:\.[0-9]+)?)%")
  dix=rx(r"DIX\s+([0-9]+(?:\.[0-9]+)?)%")
  dix_date=None
  m=re.search(r"DIX\s+(?:BULLISH|BEARISH|NEUTRAL).*?([0-9]+(?:\.[0-9]+)?)%\s*\((\d{4}-\d{2}-\d{2})\)",text,re.I|re.S)
  if m:dix=m.group(1);dix_date=m.group(2)
  signals=[]
  for tr in soup.select("table tr"):
   cells=[c.get_text(" ",strip=True) for c in tr.find_all(["th","td"])]
   if len(cells)>=4 and re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,6}",cells[0] or ""):
    if cells[1].startswith("$") and "$" in cells[3]:
     signals.append({"symbol":cells[0],"price":cells[1],"shares":cells[2],"notional":cells[3]})
  feed["darkFlowRadar"]={"updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),
    "source":"SquawkFlow","sourceUrl":"https://squawkflow.com/dark-pool-flow","dataStatus":"MODELED · NOT PRINTS",
    "trackedNotional":"$"+(tracked or "—"),"buySideEstimate":float(buy) if buy else None,
    "largestModeled":"$"+(largest or "—"),"dix":float(dix) if dix else None,"dixDate":dix_date,
    "signals":signals[:15],
    "note":"Buy/sell and block rows are modelados por SquawkFlow a partir de precios/mercado; no son ejecuciones FINRA observadas. DIX es una serie separada."}
 except Exception as e:
  print("SQUAWK DARK FLOW",type(e).__name__,str(e)[:180])

def update_squawkflow(feed):
 out={}
 headers={"Accept":"application/json","User-Agent":"MacroTerminal/6.0"}
 for key,path,params in (
   ("spxGex","/api/v1/gex/spx",None),
   ("vixTerm","/api/public/vix-term-structure",None),
   ("unusualOptions","/api/v1/options/flow/unusual",{"limit":"12"})
 ):
  try:
   r=get("https://api.squawkflow.com"+path,params,headers).json()
   if r.get("success") is not False:out[key]={"data":r.get("data"),"meta":r.get("meta"),"source":"SquawkFlow","sourceUrl":"https://squawkflow.com/docs/endpoints"}
  except Exception as e:print("SQUAWKFLOW",key,type(e).__name__,str(e)[:160])
 if out:
  feed["squawkFlow"]={"updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),**out,
    "note":"GEX SPX/VIX curve/flow from SquawkFlow public delayed data. Unusual options direction is inferred from quote location and aggregate chain activity; not confirmed trade intent."}


def _norm_dark_print(row, ticker, source):
 def pick(keys, default=None):
  for k in keys:
   if isinstance(row,dict) and row.get(k) not in (None,""): return row.get(k)
  return default
 ts=pick(["timestamp","executed_at","execution_timestamp","time","ts","t","participant_timestamp","sip_timestamp","trf_timestamp"])
 if isinstance(ts,(int,float)):
  # normalize ns/ms/s epochs
  if ts>1e17: ts=ts/1e9
  elif ts>1e14: ts=ts/1e6
  elif ts>1e11: ts=ts/1e3
  try: ts=datetime.fromtimestamp(ts,tz=timezone.utc).isoformat()
  except Exception: ts=str(ts)
 price=num(pick(["price","execution_price","trade_price"]))
 size=num(pick(["size","shares","quantity","trade_size"]))
 notional=num(pick(["notional","notional_value","premium","dollar_value"]))
 if notional is None and price is not None and size is not None:notional=price*size
 side=str(pick(["direction","side","aggressor","flow_side","nbbo_location_proxy","nbbo_side"],"UNKNOWN")).upper()
 if side in ("BUY","B","ASK","AT_ASK","AT-ASK","ABOVE_ASK"):side="BUY"
 elif side in ("SELL","S","BID","AT_BID","AT-BID","BELOW_BID"):side="SELL"
 else:side="UNKNOWN"
 conf=pick(["direction_confidence","confidence","side_confidence"])
 return {
  "ticker":ticker,"timestamp":ts,"price":price,"size":size,"notional":notional,
  "side":side,"directionConfidence":num(conf),"venue":pick(["venue","market_center","market","trf_name","trf","reported_venue"]),
  "trfId":pick(["trf_id","trfi","trfId"]),"conditions":pick(["conditions","condition_codes","trade_conditions"],[]),
  "source":source,"realPrint":True,
  "sideBasis":"NBBO-location proxy" if side!="UNKNOWN" else "Not reported / not inferred"
 }



def _parse_money_token(x):
 if x is None:return None
 s=str(x).strip().replace("$","").replace(",","")
 mult=1
 if s.upper().endswith("K"):mult=1e3;s=s[:-1]
 elif s.upper().endswith("M"):mult=1e6;s=s[:-1]
 elif s.upper().endswith("B"):mult=1e9;s=s[:-1]
 try:return float(s)*mult
 except Exception:return None

def _parse_share_token(x):
 if x is None:return None
 s=str(x).strip().replace(",","")
 mult=1
 if s.lower().endswith("k"):mult=1e3;s=s[:-1]
 elif s.lower().endswith("m"):mult=1e6;s=s[:-1]
 elif s.lower().endswith("b"):mult=1e9;s=s[:-1]
 try:return float(s)*mult
 except Exception:return None

def _parse_capitol_print_line(line):
 # Example from the public cockpit: 9:35COIN231kUBSS+0.22%
 m=re.match(r'^(\d{1,2}:\d{2}(?::\d{2})?)([A-Z][A-Z0-9.\-]{0,7})(\d+(?:[.,]\d+)?[KMB]?)([A-Z0-9\-]+)([+\-]\d+(?:\.\d+)?)%$',line.strip())
 if not m:return None
 return {"time":m.group(1),"ticker":m.group(2),"size":_parse_share_token(m.group(3)),
         "venue":m.group(4),"sessionMovePct":float(m.group(5))}

def yahoo_intraday(sym, interval="5m", range_="1d"):
 try:
  u="https://query1.finance.yahoo.com/v8/finance/chart/"+requests.utils.quote(sym,safe="")
  j=get(u,{"range":range_,"interval":interval}).json().get("chart",{}).get("result",[])
  if not j:return None
  r=j[0];ts=r.get("timestamp") or [];q=r.get("indicators",{}).get("quote",[{}])[0]
  out=[]
  for i,t in enumerate(ts):
   p=q.get("close",[None]*len(ts))[i] if i<len(q.get("close",[])) else None
   if p is not None:out.append({"ts":int(t),"price":float(p)})
  return out
 except Exception as e:
  print("YAHOO INTRADAY",sym,type(e).__name__,str(e)[:120]);return None

def chart_exchange_offexchange(sym):
 path_map={
  "SPY":"nyse-spy","QQQ":"nasdaq-qqq","AAPL":"nasdaq-aapl","NVDA":"nasdaq-nvda",
  "GLD":"nyse-gld","USO":"nyse-uso","IWM":"nyse-iwm","DIA":"nyse-dia",
  "MSFT":"nasdaq-msft","META":"nasdaq-meta","AMD":"nasdaq-amd","AMZN":"nasdaq-amzn",
  "TSLA":"nasdaq-tsla","JPM":"nyse-jpm","COIN":"nasdaq-coin","HYG":"nyse-hyg"
 }
 slug=path_map.get(sym)
 if not slug:return None
 try:
  url="https://chartexchange.com/symbol/"+slug+"/exchange-volume/dark-pool-prints/"
  html=get(url).text
  # ChartExchange has recently used a typographic apostrophe in "Today's";
  # normalise variants before parsing so a valid live snapshot is not lost.
  normalized=(html.replace("’","'").replace("‘","'").replace("&#8217;","'").replace("&#x2019;","'").replace("&rsquo;","'"))
  normalized=BeautifulSoup(normalized,"html.parser").get_text(" ",strip=True)
  m=re.search(r"Today['']s Off Exchange & Dark Pool volume is\s+([0-9,]+),\s+which is\s+([0-9.]+)%",normalized,re.I)
  m30=re.search(r"average Off Exchange & Dark Pool volume has been\s+([0-9.]+)%",normalized,re.I)
  total=re.search(r"Today['']s Lit volume is\s+([0-9,]+)",normalized,re.I)
  # Extract the public daily exchange-share percentages. This is a daily
  # aggregate series, not individual trades and not a proxy for buy/sell.
  history=[]
  soup=BeautifulSoup(html,"html.parser")
  for table in soup.find_all("table"):
   trs=table.find_all("tr")
   if not trs:continue
   headers=[re.sub(r"\s+"," "," ".join(c.stripped_strings)).strip().lower() for c in trs[0].find_all(["th","td"])]
   date_idx=next((i for i,x in enumerate(headers) if x in ("date","trading date","day")),None)
   off_idx=next((i for i,x in enumerate(headers) if "off exchange" in x),None)
   if date_idx is None or off_idx is None:continue
   for tr in trs[1:]:
    cells=[re.sub(r"\s+"," "," ".join(c.stripped_strings)).strip() for c in tr.find_all(["th","td"])]
    if max(date_idx,off_idx)>=len(cells):continue
    dm=re.search(r"(20\d{2}-\d{2}-\d{2})",cells[date_idx])
    pm=re.search(r"([0-9]+(?:\.[0-9]+)?)",cells[off_idx])
    if not dm or not pm:continue
    pct=float(pm.group(1))
    if 0<=pct<=100:history.append({"date":dm.group(1),"offExchangePct":pct})
   if history:break
  # Latest date first in the HTML table; deduplicate and retain 60 daily rows.
  bydate={x["date"]:x for x in history}
  history=sorted(bydate.values(),key=lambda x:x["date"])[-60:]
  off_shares=int(m.group(1).replace(",","")) if m else None
  off_pct=float(m.group(2)) if m else None
  lit_shares=int(total.group(1).replace(",","")) if total else None
  if off_pct is None and history:off_pct=history[-1]["offExchangePct"]
  if off_shares is None and off_pct is None:return None
  return {
   "offExchangeShares":off_shares,"offExchangePct":off_pct,
   "offExchange30dPct":float(m30.group(1)) if m30 else None,
   "litShares":lit_shares,"history":history[-60:],
   "asOf":history[-1]["date"] if history else datetime.now(timezone.utc).date().isoformat(),
   "source":"ChartExchange public exchange-volume page",
   "sourceUrl":url,
   "dataType":"DAILY OFF-EXCHANGE AGGREGATE · not individual prints"
  }
 except Exception as e:
  print("CHARTEXCHANGE DP",sym,type(e).__name__,str(e)[:140]);return None


def _nested_print_rows(obj):
 rows=[]
 if isinstance(obj,dict):
  keys={str(k).lower() for k in obj}
  if ({'ticker','symbol'} & keys) and ({'size','shares','quantity','trade_size'} & keys) and ({'price','execution_price','trade_price','last_price'} & keys):
   rows.append(obj)
  for v in obj.values(): rows.extend(_nested_print_rows(v))
 elif isinstance(obj,list):
  for v in obj: rows.extend(_nested_print_rows(v))
 return rows

def _capitol_structured_rows(soup):
 out=[]
 for tag in soup.find_all("script"):
  txt=tag.string or tag.get_text("",strip=False)
  if not txt:continue
  if tag.get("id")=="__NEXT_DATA__":
   try: out.extend(_nested_print_rows(json.loads(txt)))
   except Exception: pass
  # Look for compact JSON state blocks with obvious print keys.
  if "dark" in txt.lower() and ("price" in txt.lower()) and ("size" in txt.lower()):
   for raw in re.findall(r'(?s)\{[^{}]{0,12000}\}',txt):
    try: out.extend(_nested_print_rows(json.loads(raw)))
    except Exception: pass
 return out

def _time_to_session_ts(ts_text, series):
 if not ts_text or not series:return None
 m=re.match(r'^(\d{1,2}):(\d{2})(?::(\d{2}))?$',str(ts_text).strip())
 if not m:return None
 hh,mm,ss=int(m.group(1)),int(m.group(2)),int(m.group(3) or 0)
 try:
  ny=ZoneInfo("America/New_York")
  session=datetime.fromtimestamp(series[-1]["ts"],tz=timezone.utc).astimezone(ny).date()
  target=datetime(session.year,session.month,session.day,hh,mm,ss,tzinfo=ny).timestamp()
  return target
 except Exception:return None

def update_dark_pool_prints(feed):
 previous=feed.get("darkPoolPrints",{}) if isinstance(feed.get("darkPoolPrints"),dict) else {}
 previous_assets=previous.get("assets",{}) if isinstance(previous.get("assets"),dict) else {}
 previous_prints=previous.get("prints",[]) if isinstance(previous.get("prints"),list) else []
 prints=[]; sources=[]; assets={}
 universe={
  "SPY":{"label":"SPY","proxyFor":"S&P 500 E-Mini"},"QQQ":{"label":"QQQ","proxyFor":"Nasdaq-100"},"DIA":{"label":"DIA","proxyFor":"Dow Jones"},
  "UUP":{"label":"UUP","proxyFor":"DXY / USD Index"},"FXE":{"label":"FXE","proxyFor":"Euro FX"},"GLD":{"label":"GLD","proxyFor":"Gold"},"IAU":{"label":"iShares Gold Trust","proxyFor":"Gold"},"SLV":{"label":"SLV","proxyFor":"Silver"},
  "USO":{"label":"USO","proxyFor":"WTI"},"BNO":{"label":"BNO","proxyFor":"Brent"},"AAPL":{"label":"AAPL","proxyFor":"Equity"},"NVDA":{"label":"NVDA","proxyFor":"Equity"},"IWM":{"label":"IWM","proxyFor":"Small Caps"}
 }
 # Capitol Whale's free page has no dated, priced equity tape per row and also
 # mixes options-flow examples. Do not promote its counters or compact rows to
 # observed off-exchange executions.
 print_count=total_premium=bullish=largest=buy_pct=sell_pct=None
 structured_count=0

 for t,meta in universe.items():
  try:
   series=yahoo_intraday(t,"5m","1d") or []
   spot=series[-1]["price"] if series else None
   # Enrich every visible print with exact structured price when available; otherwise
   # use the market price nearest to the reported print time and label it as an approximation.
   arr=[]
   for p in prints:
    if p["ticker"]!=t:continue
    if p.get("price") is None:
     target=_time_to_session_ts(p.get("timestamp"),series)
     if target and series:
      nearest=min(series,key=lambda z:abs(float(z["ts"])-target))
      p["priceApprox"]=nearest["price"];p["approxTs"]=nearest["ts"]
      p["priceBasis"]="Yahoo 5m close nearest to print timestamp"
    else:
      p["priceBasis"]="Provider exact execution price"
    if p.get("price") is not None and p.get("notional") is None and p.get("size"):p["notional"]=float(p["price"])*float(p["size"])
    if p.get("priceApprox") is not None and p.get("notional") is None and p.get("size"):p["notional"]=float(p["priceApprox"])*float(p["size"])
    arr.append(p)
   cs=chart_exchange_offexchange(t) or {}
   venue_map={}
   for p in arr:
    venue=str(p.get("venue") or "TRF"); z=venue_map.setdefault(venue,{"venue":venue,"prints":0,"shares":0,"notional":0})
    z["prints"]+=1;z["shares"]+=float(p.get("size") or 0);z["notional"]+=float(p.get("notional") or 0)
   # Historical daily closes for 1W / 1M / 3M positioning context.
   # Keep the intraday series above for print-time price approximation only.
   hist_chart=chart(t) or {}
   hist_ts=hist_chart.get("timestamp") or []
   hist_close=(hist_chart.get("indicators",{}).get("quote") or [{}])[0].get("close") or []
   price_history=[{"ts":int(ts),"price":float(cl)} for ts,cl in zip(hist_ts,hist_close) if ts is not None and cl is not None]
   if len(price_history)<2:
    price_history=series[-90:]
   assets[t]={"ticker":t,"label":meta.get("label",t),"proxyFor":meta.get("proxyFor"),"lastPrice":spot,"priceSeries":price_history[-90:],"prints":arr,
     "printCount":len(arr),"shareCount":sum(float(x.get("size") or 0) for x in arr),
     "notional":sum(float(x.get("notional") or 0) for x in arr),
     "dailyOffExchange":cs,"venueClusters":sorted(venue_map.values(),key=lambda x:x["shares"],reverse=True)[:8],
     "source":"Yahoo price overlay + ChartExchange public off-exchange totals; provider-reported rows separately attributed",
     "note":"El total off-exchange no identifica operaciones individuales ni sentido comprador/vendedor. Las filas de otros proveedores se atribuyen por separado y conservan su fecha."}
  except Exception as e:print("DARK ASSET",t,type(e).__name__,str(e)[:140])

 # If a free print provider temporarily returns no rows, keep the last successful
 # snapshot visibly marked as stale instead of wiping the chart/table every refresh.
 fresh_print_count=len(prints)
 stale_symbols=[]
 for sym in universe:
  old_asset=previous_assets.get(sym) if isinstance(previous_assets.get(sym),dict) else None
  cur=assets.get(sym)
  if cur is None and old_asset:
   cur=dict(old_asset);assets[sym]=cur;stale_symbols.append(sym)
   cur['prints']=[p for p in cur.get('prints',[]) if p.get('sourceMode')=='PROVIDER_REPORTED']
   cur["dataStatus"]="STALE · último snapshot válido retenido"
   continue
  if cur is None:continue
  old_rows=[p for p in old_asset.get('prints',[]) if p.get('sourceMode')=='PROVIDER_REPORTED'] if old_asset else []
  if not cur.get("prints") and old_rows:
   cur["prints"]=old_rows[-100:]
   cur["printCount"]=len(cur["prints"])
   cur["shareCount"]=sum(float(x.get("size") or 0) for x in cur["prints"])
   cur["notional"]=sum(float(x.get("notional") or 0) for x in cur["prints"])
   cur["venueClusters"]=old_asset.get("venueClusters",cur.get("venueClusters",[]))
   cur["dataStatus"]="STALE · último snapshot de prints válido retenido"
   stale_symbols.append(sym)
  else:
   cur["dataStatus"]="REAL / DELAYED · prints públicos actualizados" if cur.get("prints") else "PRECIO DISPONIBLE · sin filas de prints públicas nuevas"
  if not cur.get("priceSeries") and old_asset and old_asset.get("priceSeries"):
   cur["priceSeries"]=old_asset["priceSeries"]
  dpx=cur.get("dailyOffExchange")
  old_dpx=old_asset.get("dailyOffExchange") if old_asset else None
  if (not isinstance(dpx,dict) or not dpx.get("offExchangePct")) and old_dpx:
   cur["dailyOffExchange"]=old_dpx
 # Merge new prints with last known valid rows by identity; latest rows win, and the
 # chart remains useful during market holidays/provider outages without relabeling old rows as current.
 def _dp_key(x):
  return (str(x.get("ticker") or ""),str(x.get("timestamp") or x.get("time") or ""),round(float(x.get("size") or 0),2))
 merged={}
 for row in previous_prints:
  if isinstance(row,dict) and row.get("sourceMode")=="PROVIDER_REPORTED":merged[_dp_key(row)]=row
 for row in prints:
  if isinstance(row,dict):merged[_dp_key(row)]=row
 merged_prints=sorted(merged.values(),key=lambda x:str(x.get("timestamp") or ""),reverse=True)[:300]
 now_stamp=datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
 has_fresh_data=bool(fresh_print_count or (print_count is not None) or (total_premium is not None))
 retained=bool(stale_symbols or (not fresh_print_count and previous_prints))
 status=("REAL / DELAYED · nuevos prints públicos" if fresh_print_count else
         "STALE · último snapshot válido retenido" if retained else
         "PRECIO/HISTÓRICO DISPONIBLE · el proveedor no expuso prints en esta consulta")
 feed["darkPoolPrints"]={
   "updated":now_stamp,"lastSuccessfulUpdate":now_stamp if has_fresh_data else previous.get("lastSuccessfulUpdate",previous.get("updated","—")),
   "prints":merged_prints,"assets":assets,"sources":list(dict.fromkeys(sources+(previous.get("sources",[]) if retained else []))),
   "printCount":None,
   "totalPremium":None,
   "bullishPct":None,
   "largestPrintPremium":None,
   "buyPct":None,
   "sellPct":None,
   "topTickers":previous.get("topTickers",[]),"structuredPrints":structured_count,
   "dataStatus":status,"staleSymbols":stale_symbols,
   "free":True,"documentedDelay":"Capitol Whale free core view is intraday; SensaMarket free view is ~4h delayed.",
   "note":"Los prints retenidos conservan su fecha de origen. Precio/serie, off-exchange y prints son campos separados; BUY/SELL se marca solo cuando la fuente lo aporta o queda explícitamente desconocido."
 }


def update_market_breadth(feed):
 """Verified daily breadth: public S&P 500 snapshot plus a calculated Nasdaq-100 constituent snapshot."""
 import csv, io
 from concurrent.futures import ThreadPoolExecutor, as_completed
 from statistics import median
 from zoneinfo import ZoneInfo
 from v7_breadth import price_metrics, same_session, nasdaq_market_file

 previous=feed.get("marketBreadth",{}) if isinstance(feed.get("marketBreadth"),dict) else {}
 # Migrate both older scalar snapshots and the newer paired shape.
 previous_sp=previous.get("sp500") if isinstance(previous.get("sp500"),dict) else previous
 previous_ndx=previous.get("nasdaq100") if isinstance(previous.get("nasdaq100"),dict) else {}
 sp_hist=list(previous.get("sp500History") or [])
 ndx_hist=list(previous.get("nasdaq100History") or [])
 now=datetime.now(timezone.utc);stamp=now.strftime("%d/%m/%Y %H:%M UTC")
 ny=ZoneInfo("America/New_York");now_et=now.astimezone(ny);today_et=now_et.date().isoformat()
 sp_url="https://raw.githubusercontent.com/DeanFinancials/deanfi-data/main/advance-decline/daily_breadth.json"
 sp=previous_sp if isinstance(previous_sp,dict) else {}
 try:
  payload=get(sp_url).json()
  meta=payload.get("metadata",{}) if isinstance(payload,dict) else {}
  data=payload.get("data",{}) if isinstance(payload,dict) else {}
  ad=data.get("advances_declines",{}) if isinstance(data,dict) else {}
  vol=data.get("volume_metrics",{}) if isinstance(data,dict) else {}
  hl=data.get("new_highs_lows",{}) if isinstance(data,dict) else {}
  ma=data.get("moving_averages",{}) if isinstance(data,dict) else {}
  total=num(ad.get("total_stocks") or meta.get("total_stocks_analyzed"))
  advances=num(ad.get("advances"));declines=num(ad.get("declines"));unchanged=num(ad.get("unchanged"))
  day=str(data.get("date") or meta.get("trading_day") or "")[:10]
  if not day or total is None or total<400 or advances is None or declines is None:
   raise ValueError("S&P 500 breadth snapshot incomplete")
  age=(now.date()-datetime.fromisoformat(day).date()).days
  if age>5:raise ValueError("S&P 500 breadth snapshot stale: "+day)
  def ma_entry(k):
   x=ma.get(k,{}) if isinstance(ma,dict) else {}
   return {"count":num(x.get("count")),"percentage":num(x.get("percentage")),"eligible":total}
  sp={
   "date":day,"updated":meta.get("generated_at") or day,"universe":"S&P 500 constituents",
   "totalStocks":total,"advances":advances,"declines":declines,"unchanged":unchanged,
   "advanceDeclineRatio":num(ad.get("advance_decline_ratio")),"advancePercentage":num(ad.get("advance_percentage")),
   "advancingVolume":num(vol.get("advancing_volume")),"decliningVolume":num(vol.get("declining_volume")),
   "advancingVolumePct":num(vol.get("advancing_volume_pct")),"volumeRatio":num(vol.get("volume_ratio")),
   "near52wHigh":num(hl.get("stocks_near_52w_high")),"near52wLow":num(hl.get("stocks_near_52w_low")),
   "near52wHighPct":num(hl.get("pct_near_52w_high")),"near52wLowPct":num(hl.get("pct_near_52w_low")),
   "above20d":ma_entry("above_20_day_ma"),"above50d":ma_entry("above_50_day_ma"),"above100d":ma_entry("above_100_day_ma"),"above200d":ma_entry("above_200_day_ma"),
   "source":"DeanFinancials/deanfi-data · Yahoo Finance/yfinance","sourceUrl":sp_url,
   "dataStatus":"REAL / DAILY · third-party calculation" if age<=1 else "REAL / DAILY · last completed trading day",
   "method":"Breadth derivada del S&P 500. Máximos/mínimos cercanos dentro del 1% del extremo anual; fuente externa de terceros, no dato oficial del índice."
  }
  sp_hist=[x for x in sp_hist if isinstance(x,dict) and x.get("date")!=day]
  sp_hist.append({k:sp.get(k) for k in ("date","advances","declines","unchanged","advancePercentage","advanceDeclineRatio","near52wHigh","near52wLow","above20d","above50d","above100d","above200d")})
  sp_hist=sorted(sp_hist,key=lambda x:str(x.get("date") or ""))[-260:]
 except Exception as e:
  print("MARKET BREADTH SP500",type(e).__name__,str(e)[:160])
  if sp:sp={**sp,"dataStatus":"STALE / UNAVAILABLE · last verified S&P 500 snapshot retained"}

 # The exchange-wide series is a separate universe from the Nasdaq-100 sample.
 nasdaq_all=previous.get('nasdaqMarket') if isinstance(previous.get('nasdaqMarket'),dict) else {}
 market_url=f'https://nasdaqtrader.com/dynamic/dailyfiles/daily{now.year}.csv'
 try:
  all_rows=nasdaq_market_file(get(market_url).text)
  if not all_rows:raise ValueError('Nasdaq Trader annual market file has no valid A/D observations')
  latest=all_rows[-1];lag=(now.date()-datetime.fromisoformat(latest['date']).date()).days
  nasdaq_all={**latest,'universe':'All Nasdaq issues', 'source':'Nasdaq Trader · Daily Market Files',
   'sourceUrl':market_url,'history':all_rows[-25:],
   'dataStatus':('EOD · official' if lag<=2 else f'DELAYED · {lag} calendar days behind'),
   'method':'Official daily advances/declines/unchanged for all Nasdaq issues. Includes more than Nasdaq-100 constituents; not an index constituent count. No per-issue 52-week high/low or SMA data in this file.'}
 except Exception as e:
  print('NASDAQ MARKET FILE',type(e).__name__,str(e)[:160])
  if nasdaq_all:nasdaq_all={**nasdaq_all,'dataStatus':'STALE · last Nasdaq Trader file retained'}

 # Calculate a real daily Nasdaq-100 breadth snapshot at most once per completed US session.
 # The source constituent list is refreshed weekly; quotes and moving averages use Yahoo daily history.
 ndx=previous_ndx if isinstance(previous_ndx,dict) else {}
 ndx_date=str(ndx.get("date") or "")
 ndx_attempt=str(previous.get("nasdaq100AttemptDate") or "")
 try:ndx_age=(now_et.date()-datetime.fromisoformat(ndx_date).date()).days if ndx_date else 999
 except Exception:ndx_age=999
 after_close=now_et.weekday()<5 and (now_et.hour>16 or (now_et.hour==16 and now_et.minute>=20))
 weekend=now_et.weekday()>=5
 # Catch up after downtime, including weekends and before the next opening.
 target=now_et.date()
 if not after_close:target-=timedelta(days=1)
 while target.weekday()>=5:target-=timedelta(days=1)
 should_calc=ndx_date<target.isoformat() and ndx_attempt!=today_et
 ndx_list_url="https://raw.githubusercontent.com/Gary-Strauss/NASDAQ100_Constituents/master/data/nasdaq100_constituents.csv"
 if should_calc:
  # Remember the attempt even if Yahoo has a temporary outage; avoid re-requesting ~100 symbols every 15 minutes.
  ndx_attempt=today_et
  try:
   csv_text=get(ndx_list_url).text
   reader=csv.DictReader(io.StringIO(csv_text))
   symbol_key=next((x for x in (reader.fieldnames or []) if x.strip().lower() in ("ticker","symbol")),None)
   symbols=list(dict.fromkeys(str(row.get(symbol_key) or "").strip().upper() for row in reader if symbol_key and str(row.get(symbol_key) or "").strip()))
   if len(symbols)<80:raise ValueError("Nasdaq-100 constituent list incomplete")
  except Exception as e:
   print("NASDAQ100 CONSTITUENTS",type(e).__name__,str(e)[:140]);symbols=[]
  if symbols:
   def member_bars(sym):
    try:
     ticker=sym.replace(".","-")
     url="https://query1.finance.yahoo.com/v8/finance/chart/"+requests.utils.quote(ticker,safe="")
     root=(get(url,{"range":"2y","interval":"1d"}).json().get("chart",{}).get("result") or [])
     if not root:return None
     rr=root[0];ts=rr.get("timestamp") or [];quote=(rr.get("indicators",{}).get("quote") or [{}])[0]
     closes=quote.get("close") or [];volumes=quote.get("volume") or []
     adj=(rr.get("indicators",{}).get("adjclose") or [{}])[0].get("adjclose") or []
     bars=[]
     for ix,epoch in enumerate(ts):
      if ix>=len(closes) or closes[ix] is None:continue
      session=datetime.fromtimestamp(float(epoch),tz=timezone.utc).astimezone(ny).date()
      if session==now_et.date() and not after_close:continue
      close=adj[ix] if ix<len(adj) and adj[ix] is not None else closes[ix]
      if close is None:continue
      bars.append({"date":session,"close":float(close),"volume":float(volumes[ix]) if ix<len(volumes) and volumes[ix] is not None else 0.0})
     bars.sort(key=lambda x:x["date"])
     return (sym,bars) if len(bars)>=2 else None
    except Exception as e:
     print("NASDAQ100 MEMBER",sym,type(e).__name__,str(e)[:90]);return None
   result=[]
   try:
    with ThreadPoolExecutor(max_workers=10) as pool:
     futs=[pool.submit(member_bars,sym) for sym in symbols]
     for fut in as_completed(futs):
      try:
       row=fut.result()
       if row:result.append(row)
      except Exception:pass
   except Exception as e:print("NASDAQ100 THREADS",type(e).__name__,str(e)[:140])
   # Never combine stale member closes with the current-session breadth sample.
   result=same_session(result)
   minimum=max(80,int(len(symbols)*0.80))
   if len(result)>=minimum:
    counts={"advances":0,"declines":0,"unchanged":0}
    win_count={k:{"advances":0,"declines":0,"unchanged":0,"eligible":0} for k in ("3s","5s","21s","YTD")}
    ma_count={20:{"above":0,"eligible":0},50:{"above":0,"eligible":0},100:{"above":0,"eligible":0},200:{"above":0,"eligible":0}}
    highs=lows=high_eligible=up_vol=down_vol=0
    new_highs=new_lows=new_eligible=0
    date_counts={};daily_changes=[];changes3=[];changes5=[];changes21=[];changes_ytd=[]
    for sym,bars in result:
     datestr=bars[-1]["date"].isoformat();date_counts[datestr]=date_counts.get(datestr,0)+1
     vals=[z["close"] for z in bars];last=vals[-1];prev=vals[-2];chg=last/prev-1 if prev else 0
     daily_changes.append(chg*100)
     if chg>1e-8:counts["advances"]+=1
     elif chg< -1e-8:counts["declines"]+=1
     else:counts["unchanged"]+=1
     if chg>0:up_vol+=bars[-1]["volume"]
     elif chg<0:down_vol+=bars[-1]["volume"]
     for n,key in ((4,"3s"),(6,"5s"),(22,"21s")):
      if len(vals)>=n and vals[-n]:
       ret=last/vals[-n]-1
       win_count[key]["eligible"]+=1
       if ret>1e-8:win_count[key]["advances"]+=1
       elif ret< -1e-8:win_count[key]["declines"]+=1
       else:win_count[key]["unchanged"]+=1
       {"3s":changes3,"5s":changes5,"21s":changes21}[key].append(ret*100)
     metrics=price_metrics(bars,now_et.year)
     if metrics['ytd'] is not None:
      ret=metrics['ytd'];win_count["YTD"]["eligible"]+=1
      if ret>1e-8:win_count["YTD"]["advances"]+=1
      elif ret< -1e-8:win_count["YTD"]["declines"]+=1
      else:win_count["YTD"]["unchanged"]+=1
      changes_ytd.append(ret*100)
     for n in (20,50,100,200):
      if len(vals)>=n:
       avg=sum(vals[-n:])/n;ma_count[n]["eligible"]+=1
       if last>avg:ma_count[n]["above"]+=1
     if metrics['nearHigh'] is not None:
      high_eligible+=1
      highs+=int(metrics['nearHigh']);lows+=int(metrics['nearLow'])
     if metrics['newClosingHigh'] is not None:
      new_eligible+=1
      new_highs+=int(metrics['newClosingHigh']);new_lows+=int(metrics['newClosingLow'])
    coverage=len(result);session=max(date_counts,key=date_counts.get)
    def ma_obj(n):
     z=ma_count[n];den=z["eligible"]
     return {"count":z["above"],"eligible":den,"percentage":round(100*z["above"]/den,2) if den else None}
    window_data={}
    for key,z in win_count.items():
     eligible=z["eligible"]
     window_data[key]={"advances":z["advances"],"declines":z["declines"],"unchanged":z["unchanged"],"eligible":eligible,
                       "advancePct":round(100*z["advances"]/eligible,2) if eligible else None}
    ndx={
     "date":session,"updated":stamp,"universe":"Nasdaq-100 constituents","totalStocks":coverage,"expectedConstituents":len(symbols),
     "coveragePct":round(100*coverage/max(len(symbols),1),1),"advances":counts["advances"],"declines":counts["declines"],"unchanged":counts["unchanged"],
     "advanceDeclineRatio":round(counts["advances"]/counts["declines"],3) if counts["declines"] else None,
     "advancePercentage":round(100*counts["advances"]/coverage,2) if coverage else None,
     "advancingVolume":up_vol,"decliningVolume":down_vol,"volumeRatio":round(up_vol/down_vol,3) if down_vol else None,
     "near52wHigh":highs,"near52wLow":lows,"highLowEligible":high_eligible,
     "newClosingHigh252":new_highs,"newClosingLow252":new_lows,"newClosingEligible":new_eligible,
     "above20d":ma_obj(20),"above50d":ma_obj(50),"above100d":ma_obj(100),"above200d":ma_obj(200),"windowBreadth":window_data,
     "medianChange1d":round(median(daily_changes),3) if daily_changes else None,
     "medianChange3s":round(median(changes3),3) if changes3 else None,"medianChange5s":round(median(changes5),3) if changes5 else None,
     "medianChange21s":round(median(changes21),3) if changes21 else None,"medianChangeYtd":round(median(changes_ytd),3) if changes_ytd else None,
     "source":"Yahoo Finance adjusted daily closes + Nasdaq-100 constituent list","sourceUrl":"https://query1.finance.yahoo.com/v8/finance/chart/",
     "constituentsUrl":ndx_list_url,"dataStatus":"REAL / EOD · calculated from public daily closes",
     "method":"Recuento de avances/descensos vs cierre previo, participación sobre SMA20/50/200 y cercanía al extremo anual dentro del 1%. Cobertura: "+str(coverage)+"/"+str(len(symbols))+" componentes disponibles."}
    ndx_hist=[x for x in ndx_hist if isinstance(x,dict) and x.get("date")!=session]
    ndx_hist.append({k:ndx.get(k) for k in ("date","advances","declines","unchanged","advancePercentage","near52wHigh","near52wLow","above20d","above50d","above100d","above200d","medianChange1d","medianChange3s","medianChange5s","medianChange21s","medianChangeYtd")})
    ndx_hist=sorted(ndx_hist,key=lambda x:str(x.get("date") or ""))[-260:]
   elif ndx:
    ndx={**ndx,"dataStatus":"STALE · insufficient Yahoo constituent coverage on this attempt"}
  elif ndx and ndx_age>4:
   ndx={**ndx,"dataStatus":"STALE · no fresh complete Nasdaq-100 breadth snapshot"}

 # Retain a single top-level S&P 500 snapshot for backward compatibility with the current UI.
 combined={**sp,"sp500":sp,"nasdaq100":ndx,"nasdaqMarket":nasdaq_all,"sp500History":sp_hist,"nasdaq100History":ndx_hist,
           "nasdaq100AttemptDate":ndx_attempt,"updated":stamp,"source":"S&P 500 public breadth snapshot + Nasdaq-100 breadth calculated from Yahoo daily closes",
           "sourceUrl":sp_url,
           "method":"La amplitud es distinta del CNN Fear & Greed. S&P 500: snapshot público calculado por terceros; Nasdaq-100: cálculos propios a partir de precios ajustados de cierre y lista de componentes."}
 feed["marketBreadth"]=combined

def update_traditional_fear_greed(feed):
 previous=feed.get("traditionalFearGreed",{}) if isinstance(feed.get("traditionalFearGreed"),dict) else {}
 def history_rows(raw):
  rows=[]
  for x in raw or []:
   if not isinstance(x,dict):continue
   xv=num(x.get("x"));yv=num(x.get("y"))
   if xv is None or yv is None or not 0<=yv<=100:continue
   try:day=datetime.fromtimestamp(xv/1000,tz=timezone.utc).strftime("%Y-%m-%d")
   except (ValueError,OverflowError,OSError):continue
   rows.append({"date":day,"value":yv})
  return sorted(rows,key=lambda x:x["date"])
 def credible_zero(snapshot):
  value=num(snapshot.get("score"))
  if value!=0:return value is not None and 0<=value<=100
  rating=str(snapshot.get("rating") or "").strip().lower()
  stamp=snapshot.get("timestamp")
  hist=snapshot.get("history") or []
  recent_values=[num(x.get("value")) for x in hist[-3:] if isinstance(x,dict)]
  recent_values=[v for v in recent_values if v is not None and 0<=v<=100]
  # A true zero is possible, but accept it only when CNN's label and nearby history corroborate it.
  return bool(stamp and "fear" in rating and (not recent_values or min(recent_values)<=3))
 result={**previous,"score":previous.get("score"),"rating":previous.get("rating","—"),
  "timestamp":previous.get("timestamp"),"previous_close":previous.get("previous_close"),
  "previous_1_week":previous.get("previous_1_week"),"previous_1_month":previous.get("previous_1_month"),
  "previous_1_year":previous.get("previous_1_year"),"history":previous.get("history",[]),
  "components":previous.get("components",{}),"source":"CNN Fear & Greed Index",
  "sourceUrl":"https://www.cnn.com/markets/fear-and-greed",
  "sourceStatus":"UNAVAILABLE · last valid snapshot retained"}
 # A previously stored 0 without a matching Fear label/timestamp/history is not a trustworthy reading.
 if not credible_zero(result):
  result["score"]=None;result["rating"]="—"
  result["sourceStatus"]="STALE · stored score failed validation; no false zero displayed"
 try:
  headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/153.0 Safari/537.36",
   "Accept":"application/json, text/plain, */*","Origin":"https://www.cnn.com","Referer":"https://www.cnn.com/"}
  d=get("https://production.dataviz.cnn.io/index/fearandgreed/graphdata",h=headers).json()
  fg=d.get("fear_and_greed",{}) if isinstance(d,dict) else {}
  current=num(fg.get("score"));rating=str(fg.get("rating") or "").strip()
  raw_hist=(d.get("fear_and_greed_historical") or {}).get("data") or []
  clean_hist=history_rows(raw_hist)
  latest_hist=clean_hist[-1]["value"] if clean_hist else None
  stamp=fg.get("timestamp")
  # CNN occasionally serves a placeholder-like 0. Accept zero only when rating, timestamp
  # and (when available) the recent history agree. Other valid scores retain the normal path.
  zero_ok=(current!=0) or bool(stamp and "fear" in rating.lower() and
   (latest_hist is None or latest_hist<=3))
  if current is not None and 0<=current<=100 and zero_ok:
   for k in ("score","rating","timestamp","previous_close","previous_1_week","previous_1_month","previous_1_year"):
    if fg.get(k) is not None:result[k]=fg.get(k)
   if clean_hist:result["history"]=clean_hist[-90:]
   components={}
   for k,v in d.items():
    if k.startswith("market_") or k in ("stock_price_strength","stock_price_breadth","put_call_options","junk_bond_demand","safe_haven_demand"):
     if isinstance(v,dict):
      val=num(v.get("score",v.get("value")))
      if val is not None and 0<=val<=100:components[k]=val
   if components:result["components"]=components
   result["sourceStatus"]="REAL / DAILY"
  else:
   result["sourceStatus"]="STALE · invalid/inconsistent CNN response; last valid snapshot retained"
 except Exception as e:
  print("CNN F&G",type(e).__name__,str(e)[:180])
 result["updated"]=datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
 feed["traditionalFearGreed"]=result

def update_traditional_sentiment(feed):
    previous=feed.get("traditionalSentiment",{}) if isinstance(feed.get("traditionalSentiment"),dict) else {}
    result={**previous,
        "source":"AAII Investor Sentiment Survey","sourceUrl":"https://www.aaii.com/sentimentsurvey",
        "sourceStatus":"UNAVAILABLE · último snapshot válido retenido"}
    try:
        html=get("https://www.aaii.com/sentimentsurvey",h={
            "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/155.0 Safari/537.36",
            "Accept":"text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language":"en-US,en;q=0.9",
            "Referer":"https://www.aaii.com/"
        }).text
        soup=BeautifulSoup(html,"html.parser")
        visible=re.sub(r"\s+"," "," ".join(soup.stripped_strings)).strip()
        low=visible.lower()

        def iso_date(value, formats):
            for fmt in formats:
                try:return datetime.strptime(value,fmt).date().isoformat()
                except (ValueError,TypeError):pass
            return None

        def make_row(date_value,bull,neutral,bear,formats):
            day=iso_date(date_value,formats)
            vals=[float(bull),float(neutral),float(bear)]
            if not day or any(v<0 or v>100 for v in vals) or abs(sum(vals)-100)>1.1:return None
            return {"date":day,"bullishPct":vals[0],"neutralPct":vals[1],"bearishPct":vals[2],"bullBearSpread":round(vals[0]-vals[2],1)}

        rows=[]
        # Parse AAII's "Recent weekly results" rows as date + bullish/neutral/bearish,
        # never confusing the survey with the daily CNN Fear & Greed score.
        hs=low.find("recent weekly results")
        he=low.find("historical view",hs+1) if hs>=0 else -1
        recent=visible[hs:he if he>hs else None] if hs>=0 else visible
        weekly_pat=re.compile(r"(\d{1,2}/\d{1,2}/\d{4})\s+(\d{1,2}(?:\.\d+)?)%\s+(\d{1,2}(?:\.\d+)?)%\s+(\d{1,2}(?:\.\d+)?)%")
        for m in weekly_pat.finditer(recent):
            row=make_row(m.group(1),m.group(2),m.group(3),m.group(4),("%m/%d/%Y","%d/%m/%Y"))
            if row:rows.append(row)

        # Table-cell fallback for markup that inserts text between the date and percentages.
        if not rows:
            for table in soup.find_all("table"):
                for tr in table.find_all("tr"):
                    cells=[re.sub(r"\s+"," "," ".join(c.stripped_strings)).strip() for c in tr.find_all(["th","td"])]
                    if not cells:continue
                    dm=re.search(r"(\d{1,2}/\d{1,2}/\d{4})",cells[0])
                    if not dm:continue
                    nums=[]
                    for cell in cells[1:]:
                        pm=re.search(r"(\d{1,2}(?:\.\d+)?)%",cell)
                        if pm:nums.append(float(pm.group(1)))
                    if len(nums)>=3:
                        row=make_row(dm.group(1),nums[0],nums[1],nums[2],("%m/%d/%Y","%d/%m/%Y"))
                        if row:rows.append(row)

        # Current summary-card fallback, read immediately after the newest "Week ending".
        if not rows:
            wm=re.search(r"Week ending\s+([A-Za-z]+\s+\d{1,2},\s+\d{4})",visible,re.I)
            if wm:
                block=visible[wm.end():wm.end()+1000]
                def labelled(label):
                    q=re.search(r"\b"+label+r"\b\s+(\d{1,2}(?:\.\d+)?)%",block,re.I)
                    return float(q.group(1)) if q else None
                bb,nn,br=labelled("Bullish"),labelled("Neutral"),labelled("Bearish")
                if None not in (bb,nn,br):
                    row=make_row(wm.group(1),bb,nn,br,("%B %d, %Y","%b %d, %Y"))
                    if row:rows.append(row)

        unique={row["date"]:row for row in rows}
        rows=sorted(unique.values(),key=lambda x:x["date"],reverse=True)[:8]
        if rows:
            latest=rows[0]
            older=rows[1] if len(rows)>1 else {}
            result.update({
                "bullishPct":latest["bullishPct"],"neutralPct":latest["neutralPct"],"bearishPct":latest["bearishPct"],
                "previousBullishPct":older.get("bullishPct",previous.get("previousBullishPct")),
                "previousNeutralPct":older.get("neutralPct",previous.get("previousNeutralPct")),
                "previousBearishPct":older.get("bearishPct",previous.get("previousBearishPct")),
                "week":latest["date"],"bullBearSpread":latest["bullBearSpread"],"history":rows,
                "sourceStatus":"REAL / WEEKLY · AAII"
            })
        else:
            print("AAII: no current weekly rows parsed; retaining the last valid snapshot")
    except Exception as e:
        print("AAII",type(e).__name__,str(e)[:180])
    result["updated"]=datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
    feed["traditionalSentiment"]=result


def update_options_market_stats(feed):
 try:
  html=get("https://www.cboe.com/data/mktstat.aspx").text
  patterns={
   "totalPutCall":r"TOTAL PUT/CALL RATIO\D+([0-9.]+)",
   "indexPutCall":r"INDEX PUT/CALL RATIO\D+([0-9.]+)",
   "etpPutCall":r"EXCHANGE TRADED PRODUCTS PUT/CALL RATIO\D+([0-9.]+)",
   "equityPutCall":r"EQUITY PUT/CALL RATIO\D+([0-9.]+)",
   "vixPutCall":r"CBOE VOLATILITY INDEX \(VIX\) PUT/CALL RATIO\D+([0-9.]+)",
   "spxPutCall":r"SPX \+ SPXW PUT/CALL RATIO\D+([0-9.]+)",
   "russellPutCall":r"MRUT PUT/CALL RATIO\D+([0-9.]+)"
  }
  out={"updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),"source":"Cboe Daily Market Statistics","sourceUrl":"https://www.cboe.com/data/mktstat.aspx","dataStatus":"REAL / DAILY · Cboe public statistics"}
  for k,p in patterns.items():
   m=re.search(p,html,re.I)
   if m:out[k]=float(m.group(1))
  def section(title):
   pos=html.upper().find(title.upper())
   if pos<0:return {}
   chunk=html[pos:pos+7000];z={}
   for metric in ("VOLUME","OPEN INTEREST"):
    m=re.search(metric+r".{0,500}?([0-9,]+)\s+([0-9,]+)\s+([0-9,]+)",chunk,re.I|re.S)
    if m:z[metric.lower().replace(" ","_")]={"call":int(m.group(1).replace(",","")),"put":int(m.group(2).replace(",","")),"total":int(m.group(3).replace(",",""))}
   return z
  for name,title in (("all","SUM OF ALL PRODUCTS"),("index","INDEX OPTIONS"),("etp","EXCHANGE TRADED PRODUCTS"),("equity","EQUITY OPTIONS")):
   z=section(title)
   if z:out[name]=z
  feed["optionsStats"]=out
 except Exception as e:print("CBOE STATS",type(e).__name__,str(e)[:180])

def update_bond_curves(feed):
 key=os.getenv("TE_API_KEY")
 if not key:return
 country_map={"us":"United States","eu":"Euro Area","de":"Germany","uk":"United Kingdom","jp":"Japan","ca":"Canada","au":"Australia","nz":"New Zealand","ch":"Switzerland"}
 term_map={"3M":"3M","1Y":"52W","2Y":"2Y","5Y":"5Y","10Y":"10Y","20Y":"20Y","30Y":"30Y"}
 buckets={}
 for typ in sorted(set(term_map.values())):
  try:
   u="https://api.tradingeconomics.com/markets/bond"
   arr=get(u,{"c":key,"type":typ}).json()
   for row in arr if isinstance(arr,list) else []:
    country=str(row.get("Country") or "").strip()
    ticker=str(row.get("Ticker") or row.get("Symbol") or "").upper()
    name=str(row.get("Name") or "")
    key_country=next((eid for eid,nm in country_map.items() if nm.lower()==country.lower()),None)
    if not key_country and "EURO AREA" in (country.upper()+" "+name.upper()+" "+ticker):
     key_country="eu"
    if not key_country:continue
    buckets[(key_country,typ)]=row
  except Exception as e:print("BONDS TE",typ,type(e).__name__,str(e)[:160])
 for eid,country in country_map.items():
  eco=feed.get("economies",{}).get(eid)
  if not eco:continue
  tenors=eco.setdefault("bonds",{}).setdefault("tenors",[])
  for term,te_type in term_map.items():
   if (eid,te_type) in buckets and not any(t.get('term')==term for t in tenors):
    tenors.append({'term':term})
  for t in tenors:
   te_typ=term_map.get(t.get("term"))
   row=buckets.get((eid,te_typ)) if te_typ else None
   if not row:continue
   last=num(row.get('Last'))
   raw_date=str(row.get('Date') or row.get('LastUpdate') or '')
   try:
    observed=datetime.fromisoformat(raw_date.replace('Z','+00:00')).date().isoformat()
   except (ValueError,TypeError):continue
   if last is None or not math.isfinite(last) or observed>datetime.now(timezone.utc).date().isoformat():continue
   t['yield']=f'{last:.3f}%'
   t.update(observedAt=observed,fetchedAt=datetime.now(timezone.utc).isoformat(),
            sourceUrl='https://api.tradingeconomics.com/markets/bond',status='delayed',unit='percent')
   t["change1d"]=row.get("DailyPercentualChange")
   t["change1w"]=row.get("WeeklyPercentualChange")
   t["change1m"]=row.get("MonthlyPercentualChange")
   # Trading Economics expresses bond-yield changes in percentage points; convert to basis points (1 pp = 100 bp).
   for target,source in (("change1dBp","DailyChange"),("change1wBp","WeeklyChange"),("change1mBp","MonthlyChange")):
    raw=num(row.get(source))
    t[target]=round(raw*100,2) if raw is not None else None
   t["source"]="Trading Economics / government bond market"
 feed["bondCurvesUpdated"]=datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")

def daily_close_pair(result):
 timestamps = result.get("timestamp", [])
 closes = result.get("indicators", {}).get("quote", [{}])[0].get("close", [])
 observations = [(stamp, close) for stamp, close in zip(timestamps, closes)
                 if isinstance(stamp, (int, float)) and isinstance(close, (int, float))
                 and math.isfinite(close) and close > 0]
 if len(observations) < 2:
  return {}
 (previous_at, previous), (latest_at, _) = observations[-2:]
 return {"observedAt":datetime.fromtimestamp(latest_at, timezone.utc).isoformat(),
         "previousClose":previous,
         "previousAt":datetime.fromtimestamp(previous_at, timezone.utc).isoformat()}


def update_markets_rotation(feed):
 from functools import lru_cache
 sector_cfg=[("Tecnología","XLK"),("Energía","XLE"),("Financieras","XLF"),("Industriales","XLI"),("Salud","XLV"),("Consumo discrecional","XLY"),("Consumo básico","XLP"),("Utilities","XLU"),("Materiales","XLB"),("Comunicación","XLC"),("REITs","XLRE")]
 style_cfg=[("Growth vs Value","VUG","VTV"),("Cíclicos vs Defensivos","XLY","XLP"),("Small vs Large","IWM","SPY"),("High Beta vs Low Vol","SPHB","SPLV"),("Nasdaq vs S&P","QQQ","SPY")]
 series_cache={}
 def series(sym):
  if sym in series_cache:return series_cache[sym]
  r=chart(sym)
  if not r:return None
  q=[float(x) for x in r.get("indicators",{}).get("quote",[{}])[0].get("close",[]) if x is not None]
  if len(q)<22:return None
  y=yahoo_ytd(sym) or {}
  series_cache[sym]={**daily_close_pair(r),"last":q[-1],"d1":(q[-1]/q[-2]-1)*100,"d3":(q[-1]/q[-4]-1)*100,"w1":(q[-1]/q[-6]-1)*100,"m1":(q[-1]/q[-22]-1)*100,"ytd":y.get("changeYtd"),
          "p1":q[-1]-q[-2],"p3":q[-1]-q[-4],"pw":q[-1]-q[-6],"pm":q[-1]-q[-22]}
  return series_cache[sym]
 def rel(a,b,key):
  x=series(a);y=series(b)
  if not x or not y:return None
  return x[key]-y[key]
 sectors=[]
 for name,sym in sector_cfg:
  x=series(sym)
  if x:
   sectors.append({"name":name,"symbol":sym,"last":x["last"],"change1d":x["d1"],
    **{key:x[key] for key in ("observedAt","previousClose","previousAt") if key in x},
    "change3s":x["d3"],"change5s":x["w1"],"change21s":x["m1"],"changeYtd":x.get("ytd"),
    "change3d":x["d3"],"change1w":x["w1"],"change1m":x["m1"],
    "pointChange1d":x["p1"],"pointChange3s":x["p3"],"pointChange5s":x["pw"],"pointChange21s":x["pm"],
    "pointChange1w":x["pw"],"pointChange1m":x["pm"],
    "vsSpy1d":rel(sym,"SPY","d1"),"vsSpy3s":rel(sym,"SPY","d3"),"vsSpy5s":rel(sym,"SPY","w1"),"vsSpy21s":rel(sym,"SPY","m1"),
    "vsSpy1w":rel(sym,"SPY","w1"),"vsSpy1m":rel(sym,"SPY","m1")})
 styles=[]
 for name,a1,b1 in style_cfg:
  a=series(a1);b=series(b1)
  styles.append({"name":name,"long":a1,"short":b1,"change1d":rel(a1,b1,"d1"),"change3s":rel(a1,b1,"d3"),
   "change5s":rel(a1,b1,"w1"),"change21s":rel(a1,b1,"m1"),
   "changeYtd":(a.get("ytd")-b.get("ytd")) if a and b and a.get("ytd") is not None and b.get("ytd") is not None else None,
   "change1w":rel(a1,b1,"w1"),"change1m":rel(a1,b1,"m1")})
 up=sum(x["change5s"]>0 for x in sectors);down=sum(x["change5s"]<0 for x in sectors);neutral=len(sectors)-up-down
 sentiment={"bullishPct":round(up*100/len(sectors),1) if sectors else None,"neutralPct":round(neutral*100/len(sectors),1) if sectors else None,"bearishPct":round(down*100/len(sectors),1) if sectors else None}
 breadth_proxy={}
 try:
  rsp=series("RSP");spy=series("SPY");iwm=series("IWM");qqew=series("QQEW");qqq=series("QQQ")
  if rsp and spy:
   breadth_proxy["sp500EqualWeightVsCap"]={"threeSessionRelativePct":round(rsp["d3"]-spy["d3"],3),"fiveSessionRelativePct":round(rsp["w1"]-spy["w1"],3),"twentyOneSessionRelativePct":round(rsp["m1"]-spy["m1"],3),"equalWeightTicker":"RSP","capWeightTicker":"SPY"}
  if qqew and qqq:
   breadth_proxy["nasdaqEqualWeightVsCap"]={"threeSessionRelativePct":round(qqew["d3"]-qqq["d3"],3),"fiveSessionRelativePct":round(qqew["w1"]-qqq["w1"],3),"twentyOneSessionRelativePct":round(qqew["m1"]-qqq["m1"],3),"equalWeightTicker":"QQEW","capWeightTicker":"QQQ"}
  for name,left,right in (("rspVsRussell",rsp,iwm),("spyVsRussell",spy,iwm)):
   if left and right:
    breadth_proxy[name]={"fiveSessionRelativePct":round(left['w1']-right['w1'],3),
                         "twentyOneSessionRelativePct":round(left['m1']-right['m1'],3),
                         "method":"Difference of ETF percentage returns; Russell 2000 proxy is IWM, not the index itself.",
                         "source":"Yahoo Finance daily ETF closes"}
 except Exception as e:print("BREADTH PROXY",type(e).__name__,str(e)[:120])
 if len(sectors) != len(sector_cfg):
  raise ValueError("Incomplete sector universe; previous rotation snapshot retained")
 feed["rotation"]={"updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),"sectors":sectors,"styles":styles,"sentimentTraditional":sentiment,"breadthProxy":breadth_proxy,
  "method":"ETF sectorial: retornos 1D/3/5/21 sesiones/YTD + fuerza relativa vs SPY. RSP/SPY, QQEW/QQQ y comparaciones con IWM son diferencias de rentabilidad de ETF, no recuentos de acciones ni señales causales."}

def update_global_markets(feed):
 regions={
  "ASIA":[("Hong Kong · Hang Seng","^HSI"),("Japón · Nikkei 225","^N225"),("Corea del Sur · KOSPI","^KS11"),("China continental · Shanghai Composite","000001.SS"),("Taiwán · TAIEX","^TWII"),("India · Nifty 50","^NSEI")],
  "EUROPA":[("STOXX Europe 600","^STOXX"),("Alemania · DAX","^GDAXI"),("Reino Unido · FTSE 100","^FTSE"),("Francia · CAC 40","^FCHI"),("España · IBEX 35","^IBEX"),("Suiza · SMI","^SSMI")]
 }
 out={}
 observed_count=0
 for region,items in regions.items():
  arr=[]
  for name,sym in items:
   r=chart(sym);y=yahoo_ytd(sym) or {}
   q=[float(x) for x in (r or {}).get("indicators",{}).get("quote",[{}])[0].get("close",[]) if x is not None] if r else []
   if len(q)<22:continue
   arr.append({**daily_close_pair(r),"name":name,"symbol":sym,"last":q[-1],"change1d":(q[-1]/q[-2]-1)*100,
    "change3s":(q[-1]/q[-4]-1)*100,"change5s":(q[-1]/q[-6]-1)*100,"change21s":(q[-1]/q[-22]-1)*100,"changeYtd":y.get("changeYtd"),"ytdStart":y.get("ytdStart"),
    "change1w":(q[-1]/q[-6]-1)*100,"change1m":(q[-1]/q[-22]-1)*100,
    "pointChange1d":q[-1]-q[-2],"pointChange3s":q[-1]-q[-4],"pointChange5s":q[-1]-q[-6],"pointChange21s":q[-1]-q[-22],
    "source":"Yahoo Finance public market data"})
  previous = {row["symbol"]:row for row in feed.get("globalMarkets", {}).get("regions", {}).get(region, [])}
  fresh = {row["symbol"]:row for row in arr}
  observed_count += len(fresh)
  out[region]=[fresh[sym] if sym in fresh else {**previous[sym],"sourceStatus":"retained"}
               for _,sym in items if sym in fresh or sym in previous]
 if not observed_count:
  raise ValueError("No regional prices returned; previous market snapshot retained")
 feed["globalMarkets"]={"updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),"regions":out,"source":"Yahoo Finance public market data",
  "method":"Índices por región: 1D, 3, 5 y 21 sesiones, y YTD. Se usan cierres observados; el fin de semana conserva el último cierre."}

def _cmc_day(timestamp):
 if timestamp is None:return None
 try:
  # CMC can return Unix seconds/milliseconds or an ISO timestamp.
  if isinstance(timestamp,(int,float)) or re.fullmatch(r"\d+(?:\.\d+)?",str(timestamp).strip()):
   raw=float(timestamp)
   if raw>10_000_000_000:raw/=1000.0
   return datetime.fromtimestamp(raw,tz=timezone.utc).strftime("%Y-%m-%d")
  return datetime.fromisoformat(str(timestamp).replace("Z","+00:00")).astimezone(timezone.utc).strftime("%Y-%m-%d")
 except (TypeError,ValueError,OverflowError):return None

def update_crypto_sentiment(feed):
 previous=feed.get("cryptoSentiment",{}) if isinstance(feed.get("cryptoSentiment"),dict) else {}
 fg=[]; cmc_ok=False
 try:
  fg=get("https://pro-api.coinmarketcap.com/public-api/v3/fear-and-greed/historical",{"start":"1","limit":"120","convert":"USD"}).json().get("data",[])
  if isinstance(fg,dict):fg=fg.get("data") or []
  fg=fg if isinstance(fg,list) else []
  cmc_ok=bool(fg)
 except Exception as e:print("CMC CRYPTO FNG",type(e).__name__,str(e)[:180])
 prior_fg=previous.get("fearGreed",{}) if isinstance(previous.get("fearGreed"),dict) else {}
 fg_now=fg[0] if fg else {}
 fg_prev=fg[1] if len(fg)>1 else {}
 fng_by_date={};hist_fng=[]
 for item in fg:
  day=_cmc_day(item.get("timestamp"))
  val=num(item.get("value"))
  if day is None or val is None:continue
  fng_by_date[day]=val
  hist_fng.append({"date":day,"value":val,"classification":item.get("value_classification")})
 if not hist_fng:
  hist_fng=list(prior_fg.get("history") or [])
  fng_by_date={x.get("date"):num(x.get("value")) for x in hist_fng if x.get("date") and num(x.get("value")) is not None}
 # Normaliza el histórico a orden cronológico. Algunos feeds devuelven los días más recientes primero.
 hist_fng=sorted(hist_fng,key=lambda x:str(x.get("date") or ""))
 fng_by_date={x.get("date"):num(x.get("value")) for x in hist_fng if x.get("date") and num(x.get("value")) is not None}
 # El proveedor actual puede traer el valor de hoy aunque aún no aparezca en su histórico.
 today_utc=datetime.now(timezone.utc).strftime("%Y-%m-%d")
 if fg_now.get("value") is not None:
  current_value=num(fg_now.get("value"))
  if current_value is not None:
   fng_by_date[today_utc]=current_value
   if not any(x.get("date")==today_utc for x in hist_fng):
    hist_fng.append({"date":today_utc,"value":current_value,"classification":fg_now.get("value_classification")})
    hist_fng=sorted(hist_fng,key=lambda x:str(x.get("date") or ""))
 btc=chart("BTC-USD");eth=chart("ETH-USD")
 def ret(r,sym):
  q=[float(x) for x in r.get("indicators",{}).get("quote",[{}])[0].get("close",[]) if x is not None] if r else []
  if len(q)<22:return None
  ytd=yahoo_ytd(sym) or {}
  return {"change1d":(q[-1]/q[-2]-1)*100,"change3s":(q[-1]/q[-4]-1)*100,"change5s":(q[-1]/q[-6]-1)*100,
          "change21s":(q[-1]/q[-22]-1)*100,"changeYtd":ytd.get("changeYtd"),
          "change1w":(q[-1]/q[-6]-1)*100,"change1m":(q[-1]/q[-22]-1)*100,"last":q[-1]}
 btc_history=[]
 try:
  stamps=btc.get("timestamp",[]) if btc else []
  q=btc.get("indicators",{}).get("quote",[{}])[0].get("close",[]) if btc else []
  for stamp,val in list(zip(stamps,q))[-120:]:
   if val is None:continue
   day=datetime.fromtimestamp(float(stamp),tz=timezone.utc).strftime("%Y-%m-%d")
   fg_value=fng_by_date.get(day)
   # El índice se publica una vez al día. Si el proveedor ya tiene el valor de hoy,
   # úsalo también para el último punto aunque la serie histórica aún no lo haya incluido.
   today_utc=datetime.now(timezone.utc).strftime("%Y-%m-%d")
   if fg_value is None and day==today_utc and fg_now.get("value") is not None:
    fg_value=num(fg_now.get("value"))
   btc_history.append({"date":day,"price":float(val),"fearGreed":fg_value})
 except Exception as e:print("CRYPTO BTC HISTORY",type(e).__name__,str(e)[:120])
 if not btc_history:btc_history=list(previous.get("btcHistory") or [])
 feed["cryptoSentiment"]={
  "updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),
  "fearGreed":{"value":num(fg_now.get("value")) if cmc_ok else prior_fg.get("value"),"classification":fg_now.get("value_classification") if cmc_ok else prior_fg.get("classification"),"previous":num(fg_prev.get("value")) if cmc_ok else prior_fg.get("previous"),"history":hist_fng[-120:]},
  "btc":ret(btc,"BTC-USD") or previous.get("btc"),"eth":ret(eth,"ETH-USD") or previous.get("eth"),"btcHistory":btc_history,
  "source":"CoinMarketCap Fear & Greed + Yahoo Finance","sourceUrl":"https://coinmarketcap.com/charts/",
  "sourceStatus":"REAL / DAILY" if cmc_ok else "UNAVAILABLE · last valid CMC snapshot retained",
  "dataStatus":"REAL / DAILY · CMC Fear & Greed is published at 00:00 UTC; BTC series from public market chart data."
}

def update_bond_market(feed):
 out=[]
 for name,sym in (("Treasuries largos","TLT"),("Treasuries intermedios","IEF"),("Treasuries cortos","SHY"),("High Yield","HYG"),("Investment Grade","LQD")):
  r=chart(sym)
  if not r:continue
  q=[float(x) for x in r.get("indicators",{}).get("quote",[{}])[0].get("close",[]) if x is not None]
  if len(q)<22:continue
  ytd=yahoo_ytd(sym) or {}
  dates=[datetime.fromtimestamp(float(ts),tz=timezone.utc).date().isoformat() for ts,value in zip(r.get('timestamp') or [],r.get('indicators',{}).get('quote',[{}])[0].get('close',[])) if value is not None]
  out.append({"name":name,"symbol":sym,"last":q[-1],"observedAt":dates[-1] if dates else None,
   "source":"Yahoo Finance daily ETF closes","sourceUrl":"https://finance.yahoo.com/quote/"+sym+"/", "change1d":(q[-1]/q[-2]-1)*100,
   "change3s":(q[-1]/q[-4]-1)*100,"change5s":(q[-1]/q[-6]-1)*100,"change21s":(q[-1]/q[-22]-1)*100,"changeYtd":ytd.get("changeYtd"),
   "change1w":(q[-1]/q[-6]-1)*100,"change1m":(q[-1]/q[-22]-1)*100})
 feed["bondMarket"]={"updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),"markets":out,
  "method":"Retornos de ETFs de bonos: 1D, 3S, 5S, 21S e YTD; complementan, no sustituyen, los rendimientos soberanos por economía."}

def enrich_feed(feed):
 for name,fn in (("FX",update_fx),("COT",update_cot),("OPTIONS",update_options),("MARKET_BREADTH",update_market_breadth),("DARK_POOLS",update_dark_pools),("DARK_PRINTS",update_dark_pool_prints),("DARK_FLOW",update_dark_flow_radar),("SQUAWKFLOW",update_squawkflow),("ROTATION",update_markets_rotation),("GLOBAL_MARKETS",update_global_markets),("CRYPTO",update_crypto_sentiment),("BONDS",update_bond_market),("BOND_CURVES",update_bond_curves),("SENTIMENT",update_traditional_sentiment),("OPTION_STATS",update_options_market_stats),("TRAD_FG",update_traditional_fear_greed)):
  try:
   fn(feed)
  except Exception as e:
   print(name,type(e).__name__,str(e)[:180])
def update_risk(feed):
 data=[]
 for n,sym in YAHOO.items():
  r=chart(sym)
  q=[float(x) for x in (r or {}).get("indicators",{}).get("quote",[{}])[0].get("close",[]) if x is not None] if r else []
  if len(q)<22:continue
  last=q[-1]
  data.append({"name":n,"symbol":sym,"value":last,
   "change1d":(last/q[-2]-1)*100,"change1w":(last/q[-6]-1)*100,"change1m":(last/q[-22]-1)*100,
   "pointChange1d":last-q[-2],"pointChange1w":last-q[-6],"pointChange1m":last-q[-22],
   "role":ROLES.get(n,"Confirmación")})
 by={x["name"]:x for x in data};score=50.0;comp=[]
 def add(n,p,w):
  nonlocal score;score+=p;comp.append((p,n,w))
 for n,w in [("SP500",8),("NASDAQ",8)]:
  if n in by:add(n,max(-w,min(w,by[n]["change1w"]*w/1.5)),"tendencia 1S")
 if "VIX" in by:
  v=by["VIX"]["value"];add("VIX",8 if v<15 else 4 if v<20 else -4 if v<25 else -8,"nivel de volatilidad")
 if "VVIX" in by:
  v=by["VVIX"]["value"];add("VVIX",4 if v<90 else 1 if v<105 else -2 if v<115 else -4,"volatilidad de volatilidad")
 if "SKEW" in by:
  v=by["SKEW"]["value"];add("SKEW",3 if v<120 else 1 if v<130 else -2 if v<140 else -4,"riesgo de cola")
 if "MOVE" in by:
  v=by["MOVE"]["value"];add("MOVE",3 if v<70 else 1 if v<85 else -2 if v<110 else -5,"volatilidad de bonos")
 for n,w in [("AUDJPY",2),("DXY",-2),("COPPER",1.5),("BTC",.8),("HYG",1.5),("LQD",1)]:
  if n in by:add(n,max(-5,min(5,by[n]["change1w"]*w)),"confirmación intermercado")
 if "GOLD" in by:add("GOLD",max(-3,min(3,-by["GOLD"]["change1w"]*1.2)),"demanda defensiva")
 if "BRENT" in by and "WTI" in by:
  oil=max(by["BRENT"]["change1w"],by["WTI"]["change1w"]);add("OIL",-2 if oil>6 else -1 if oil<-6 else 0,"shock energético contextual")
 if "TLT" in by and "SPY" in by:add("TLT/SPY",max(-3,min(3,-(by["TLT"]["change1w"]-by["SPY"]["change1w"])*1.5)),"duración vs acciones")
 score=max(0,min(100,score));label="RISK ON" if score>=65 else "RISK OFF" if score<=35 else "NEUTRAL / MIXTO"
 pos=sum(p>.4 for p,_,_ in comp);neg=sum(p<-.4 for p,_,_ in comp)
 conf=round(max(35,min(90,55+min(20,abs(pos-neg)*3)-(10 if pos and neg and abs(pos-neg)<=1 else 0))))
 why={"SP500":"la bolsa amplia acompaña el apetito por riesgo","NASDAQ":"la beta alta acompaña el régimen","VIX":"la volatilidad bursátil está contenida","VVIX":"la volatilidad de la volatilidad no muestra estrés","SKEW":"el riesgo de cola no muestra tensión extrema","MOVE":"la volatilidad de bonos no muestra estrés significativo","HYG":"el crédito high yield acompaña el régimen","LQD":"el crédito investment grade acompaña el régimen","DXY":"el dólar actúa como refugio/liquidez","AUDJPY":"el carry confirma apetito por riesgo","COPPER":"el cobre acompaña la demanda cíclica","GOLD":"el oro muestra demanda defensiva","BTC":"cripto acompaña liquidez/beta","TLT/SPY":"la duración frente a acciones aporta contexto","OIL":"el petróleo aporta contexto de inflación/crecimiento"}
 positives=sorted([x for x in comp if x[0]>0],reverse=True)[:5];negatives=sorted([x for x in comp if x[0]<0])[:5]
 feed["riskOnOff"]={"updated":datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),"score":round(score,1),"label":label,"confidence":conf,
  "method":"Composite intermercado. 1D/5S/21S = retorno del último cierre disponible; pointChange = cambio absoluto en unidades del propio activo.",
  "assets":data,"confirmations":[f"{n}: {why.get(n,w)}." for _,n,w in positives],"tensions":[f"{n}: {why.get(n,w)}." for _,n,w in negatives],
  "coverage":{"totalAssets":len(data),"windows":["1D","5S","21S"],"symbols":[x["symbol"] for x in data]}}



