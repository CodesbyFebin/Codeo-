"""Real offline flite speech or configured Sarvam REST, normalized to chapter slots."""
import base64, json, os, subprocess, urllib.request, wave
from pathlib import Path
from renderer.render import chapter_durations, probe_duration

def run(args):
    subprocess.run(['ffmpeg','-y','-v','error','-threads','2',*args],check=True,capture_output=True,timeout=120)

def sarvam(text,language,dest):
    key=os.environ.get('SARVAM_API_KEY')
    if not key: raise RuntimeError('Sarvam API key is not configured')
    data={'text':text,'language_code':language,'model':'bulbul:v3','speaker':os.environ.get('SARVAM_SPEAKER','priya')}
    req=urllib.request.Request('https://api.sarvam.ai/text-to-speech',data=json.dumps(data).encode(),headers={'Content-Type':'application/json','api-subscription-key':key})
    try:
        with urllib.request.urlopen(req, timeout=45) as response: result=json.loads(response.read(8_000_000))
        dest.write_bytes(base64.b64decode(result['audios'][0],validate=True))
    except Exception as exc: raise RuntimeError('Sarvam TTS request failed; check provider configuration and quota') from exc

def tempo_filters(ratio):
    filters=[]
    while ratio>2: filters.append('atempo=2');ratio/=2
    if ratio>1: filters.append(f'atempo={ratio:.6f}')
    return filters

def narrate(chapters,duration,work,provider='flite',language='en-IN'):
    work=Path(work); work.mkdir(parents=True,exist_ok=True)
    slots=chapter_durations(len(chapters),duration); paths=[]; texts=[]
    if provider not in ('flite','sarvam'): raise ValueError('unknown narration provider')
    if provider=='flite' and language!='en-IN': raise ValueError('offline flite supports English only')
    for i,(ch,slot) in enumerate(zip(chapters,slots)):
        # Separate concise narration from visual body; captions exactly match spoken text.
        text=' '.join(str(ch.get('narration') or ch['title']).split())[:400]
        if not text: raise ValueError('empty narration')
        raw=work/f'raw-{i:02}.wav'; out=work/f'voice-{i:02}.wav'
        if provider=='sarvam': sarvam(text,language,raw)
        else:
            txt=work/f'text-{i:02}.txt';txt.write_text(text,encoding='utf-8')
            # Use a controlled local path and subprocess argv; input is read as text, never interpreted as a filter.
            subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i',f'flite=textfile={txt.name}:voice=slt','-ar','48000','-ac','1',raw.name],cwd=work,check=True,capture_output=True,timeout=30)
        measured=probe_duration(raw); ratio=max(1,measured/max(slot-.08,.1))
        if ratio>4: raise ValueError('Narration is too long for the selected duration; increase duration or shorten script')
        filters=tempo_filters(ratio)+['apad',f'atrim=duration={slot:.8f}']
        run(['-i',str(raw),'-af',','.join(filters),'-ar','48000','-ac','1','-c:a','pcm_s16le',str(out)])
        paths.append(out);texts.append(text)
    combined=work/'narration.wav'
    with wave.open(str(combined),'wb') as dest:
        dest.setnchannels(1);dest.setsampwidth(2);dest.setframerate(48000)
        for p in paths:
            with wave.open(str(p),'rb') as src: dest.writeframes(src.readframes(src.getnframes()))
    return combined,texts
