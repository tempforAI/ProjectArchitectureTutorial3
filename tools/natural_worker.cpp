// Persistent CPU worker method shared from Tutorial2; optional fixed alternate seed for measured cadence retry.
// Local continuous Mandarin TTS worker; public ABI of pinned qwentts.cpp.
// Each stdin line is one complete semantic paragraph. Binary stdout frames:
// "QPCM" + little-endian uint32 sample count + signed 16-bit mono PCM at 24 kHz.
// No voice cloning, network calls, or user-controlled filenames.
#include "qwen.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <iostream>
#include <string>
#include <vector>
static bool emit_u32(uint32_t n) {
    unsigned char b[4]={static_cast<unsigned char>(n),static_cast<unsigned char>(n>>8),static_cast<unsigned char>(n>>16),static_cast<unsigned char>(n>>24)};
    return std::fwrite(b,1,4,stdout)==4;
}
int main(int argc,char **argv) {
    if(argc!=4){std::fprintf(stderr,"usage: natural-voice TALKER CODEC SPEAKER\n");return 2;}
    qt_init_params init{};qt_init_default_params(&init);init.talker_path=argv[1];init.codec_path=argv[2];init.device="CPU";
    qt_context *q=qt_init(&init);
    if(!q){std::fprintf(stderr,"init error: %s\n",qt_last_error());return 3;}
    const char *style="用自然标准普通话。你在和坐在对面的同事解释一个真实业务例子，说得清楚、亲切。按意思连贯地讲，轻重有别，问句自然，不要朗诵或字字用力。";
    std::string paragraph;int status=0;
    while(std::getline(std::cin,paragraph)){
        if(paragraph.empty() || paragraph.size()>2200){status=4;break;}
        int64_t seed=20270101;
        if(paragraph.rfind("@seed=",0)==0){
            auto sep=paragraph.find('\t');
            if(sep==std::string::npos){status=4;break;}
            auto seed_text=paragraph.substr(6,sep-6);
            if(seed_text!="20270101" && seed_text!="20270102" && seed_text!="20270103"){status=4;break;}
            seed=std::stoll(seed_text);paragraph=paragraph.substr(sep+1);
            if(paragraph.empty()||paragraph.size()>2200){status=4;break;}
        }
        qt_tts_params p{};qt_tts_default_params(&p);p.text=paragraph.c_str();p.lang="chinese";p.speaker=argv[3];p.instruct=style;p.seed=seed;p.max_new_tokens=1100;
        qt_audio a{};qt_status rc=qt_synthesize(q,&p,&a);
        if(rc!=QT_STATUS_OK || a.sample_rate!=24000 || a.channels!=1 || !a.samples || a.n_samples<2400 || a.n_samples>2170000){
            std::fprintf(stderr,"synthesis error: %s; status=%d, rate=%d, samples=%d\n",qt_last_error(),static_cast<int>(rc),a.sample_rate,a.n_samples);
            qt_audio_free(&a);status=5;break;
        }
        std::vector<unsigned char> pcm(static_cast<size_t>(a.n_samples)*2);
        bool finite=true;
        for(int i=0;i<a.n_samples;++i){
            if(!std::isfinite(a.samples[i])){finite=false;break;}
            int16_t v=static_cast<int16_t>(std::lrint(std::clamp(a.samples[i],-0.999f,0.999f)*32767.f));
            uint16_t u=static_cast<uint16_t>(v);size_t j=static_cast<size_t>(i)*2;
            pcm[j]=static_cast<unsigned char>(u);pcm[j+1]=static_cast<unsigned char>(u>>8);
        }
        if(!finite||std::fwrite("QPCM",1,4,stdout)!=4||!emit_u32(static_cast<uint32_t>(a.n_samples))||std::fwrite(pcm.data(),1,pcm.size(),stdout)!=pcm.size()||std::fflush(stdout)!=0)status=6;
        qt_audio_free(&a);if(status)break;
    }
    qt_free(q);return status;
}
