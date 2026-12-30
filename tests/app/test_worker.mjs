// HTTP boundary checks; SQL lease/ownership behavior is exercised separately
// against PostgreSQL by test_deployment_storage.py.
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';
import worker from '../../deploy/worker/src/index.js';

globalThis.crypto ||= webcrypto;
const A='00000000-0000-4000-8000-000000000001';
const B='00000000-0000-4000-8000-000000000002';
const P='00000000-0000-4000-8000-000000000003';
const J='1234567890abcdef1234567890abcdef';
const V='00000000-0000-4000-8000-000000000004';

class Bucket {
    values=new Map();
    async put(key,value) {
        this.values.set(key,typeof value==='string'?value:new TextDecoder().decode(value));
    }
    async get(key) {
        if(!this.values.has(key)) return null;
        const text=this.values.get(key);
        return {body:new Response(text).body,size:new TextEncoder().encode(text).length,httpEtag:'"test"',
            text:async()=>text,json:async()=>JSON.parse(text)};
    }
    async delete(key) { this.values.delete(key); }
}

function setup(handler) {
    const calls=[];
    const env={SUPABASE_URL:'https://db.example',SUPABASE_ANON_KEY:'sb_publishable_example',
        SUPABASE_SERVICE_ROLE_KEY:'sb_secret_example',CRAWLER_TOKEN:'crawler-test-token-01234567890123456789',
        ADMIN_USER_IDS:A,APP_ORIGINS:'https://pages.example',ARCHIVES:new Bucket(),NOTES:new Bucket()};
    const original=globalThis.fetch;
    globalThis.fetch=async (url,options={})=>{
        const parsed=new URL(url);
        const input=options.body?JSON.parse(options.body):{};
        calls.push({url:parsed,options,input});
        if(parsed.pathname==='/auth/v1/user') {
            const token=options.headers.Authorization;
            return Response.json({id:token==='Bearer user-b'?B:A,email:'account@example.test'});
        }
        const value=await handler(parsed.pathname.split('/').at(-1),input,options);
        return value instanceof Response?value:Response.json(value);
    };
    return {env,calls,restore:()=>{globalThis.fetch=original;},
        send:(path,options={})=>worker.fetch(new Request('https://api.example/api'+path,options),env)};
}

test('CORS rejects unlisted origins before accessing storage',async()=>{
    const state=setup(()=>{throw new Error('must not fetch');});
    try {
        const response=await state.send('/catalog',{headers:{Origin:'https://evil.example'}});
        assert.equal(response.status,403);
        assert.equal(state.calls.length,0);
        assert.equal(response.headers.get('Access-Control-Allow-Origin'),null);
    } finally {state.restore();}
});

test('preflight allows the configured Pages origin',async()=>{
    const state=setup(()=>null);
    try {
        const response=await state.send('/user/state',{method:'OPTIONS',headers:{Origin:'https://pages.example'}});
        assert.equal(response.status,204);
        assert.equal(response.headers.get('Access-Control-Allow-Origin'),'https://pages.example');
    } finally {state.restore();}
});

test('guests can refresh an approved catalog ID through their own operation result',async()=>{
    const route='/problem/difficulties/refresh';
    let queued;
    let complete=false;
    const result={ok:true,data:{checked:1,failed:0,ratings:{[P]:{level:12}}}};
    const state=setup((name,input)=>{
        if(name==='deployment_rate_limit') return true;
        if(name==='deployment_enqueue') {
            queued=input;
            return {id:J,status:'QUEUED'};
        }
        if(name==='deployment_job') {
            if(input.p_owner!==queued.p_owner) return null;
            return {id:J,kind:'admin',source:'admin-op',request:queued.p_payload,
                status:complete?'DONE':'QUEUED',resultKey:complete?'refresh':null,
                createdAt:1700000000,updatedAt:1700000000};
        }
        if(name==='deployment_status') throw new TypeError('Health request failed.');
        throw new Error(name);
    });
    try {
        const headers={'Content-Type':'application/json','X-PS-Guest':'a'.repeat(64)};
        const response=await state.send(route,{method:'POST',headers,body:JSON.stringify({problemIds:[P,P]})});
        assert.equal(response.status,202);
        assert.deepEqual(await response.json(),{ok:true,operation:{jobId:J}});
        assert.deepEqual(queued.p_payload,{route,body:{problemIds:[P]}});
        assert.match(queued.p_owner,/^guest:/);
        const pending=await state.send('/operation/result?id='+J,{headers});
        assert.equal(pending.status,202);
        assert.equal((await pending.json()).job.status,'QUEUED');
        complete=true;
        await state.env.ARCHIVES.put('refresh',JSON.stringify(result));
        assert.deepEqual(await (await state.send('/operation/result?id='+J,{headers})).json(),result);
        assert.equal((await state.send('/job/result?id='+J,{headers})).status,403);
        const other={'X-PS-Guest':'b'.repeat(64)};
        assert.equal((await state.send('/operation/result?id='+J,{headers:other})).status,404);
        assert.equal((await state.send(route,{method:'POST',headers,body:JSON.stringify({problemIds:['https://solved.ac/p/1']})})).status,400);
    } finally {state.restore();}
});

test('catalog streams its JSON envelope and uses the public key',async()=>{
    const state=setup(()=>({contests:[],problems:[],rawOrder:{}}));
    try {
        const response=await state.send('/catalog');
        assert.deepEqual(await response.json(),{ok:true,data:{contests:[],problems:[],rawOrder:{}}});
        assert.equal(state.calls[0].options.headers.apikey,'sb_publishable_example');
        assert.equal(state.calls[0].options.headers.Authorization,undefined);
    } finally {state.restore();}
});

test('a browser cannot use crawler routes without the dedicated secret',async()=>{
    const state=setup(()=>{throw new Error('must not fetch');});
    try {
        assert.equal((await state.send('/agent/claim',{method:'POST',headers:{Authorization:'Bearer user-a'}})).status,401);
        assert.equal(state.calls.length,0);
    } finally {state.restore();}
});

test('an anonymous import queues only canonical supported judge URLs',async()=>{
    let queued;
    const state=setup((name,input)=>{
        if(name==='deployment_rate_limit')return true;
        if(name==='deployment_enqueue') {
            queued=input;
            return {id:J,status:'QUEUED',attempts:0,createdAt:1,updatedAt:1};
        }
        throw new Error(name);
    });
    try {
        const options={method:'POST',headers:{'Content-Type':'application/json','X-PS-Guest':'a'.repeat(64)},
            body:JSON.stringify({url:'https://atcoder.jp/contests/agc078'})};
        assert.equal((await state.send('/enqueue/fetch/atcoder/contest',options)).status,202);
        assert.match(queued.p_owner,/^guest:[a-f0-9]{64}$/);
        assert.equal(queued.p_payload.native_id,'agc078');
        options.body=JSON.stringify({url:'http://127.0.0.1/private'});
        assert.equal((await state.send('/enqueue/fetch/atcoder/contest',options)).status,400);
    } finally {state.restore();}
});

test('job lookup receives the authenticated owner rather than caller input',async()=>{
    let owner;
    const state=setup((name,input)=>{
        if(name==='deployment_job'){owner=input.p_owner;return null;}
        throw new Error(name);
    });
    try {
        const response=await state.send(`/job/result?id=${J}&owner=user:${B}`,{headers:{Authorization:'Bearer user-a'}});
        assert.equal(response.status,404);
        assert.equal(owner,'user:'+A);
    } finally {state.restore();}
});

test('DOJ fetches normalize public URLs and a signed import uses the finished contest job',async()=>{
    const contest='https://doj.kr/en/contests/dc9';
    const native={source:'doj',url:contest,problemCount:1,problems:[{url:'https://doj.kr/en/problems/897',index:'D'}]};
    let queued;
    const state=setup((name,input)=>{
        if(name==='deployment_rate_limit') return true;
        if(name==='deployment_enqueue') {
            queued=input;
            return {id:J,status:'QUEUED',attempts:0,createdAt:1,updatedAt:1};
        }
        if(name==='deployment_job') {
            if(input.p_owner!==queued.p_owner) return null;
            return {id:J,status:'DONE',kind:'fetch',source:'doj',request:queued.p_payload,resultKey:'round'};
        }
        if(name==='import_round') {
            assert.deepEqual(input,{p_source:'doj',p_native:native,p_user_id:queued.p_owner==='user:'+A?A:null});
            return {saved:{platforms:['doj']}};
        }
        throw new Error(name);
    });
    try {
        const headers={'Content-Type':'application/json',Authorization:'Bearer user-a'};
        const post=(route,body)=>state.send(route,{method:'POST',headers,body:JSON.stringify(body)});
        const problem=new URLSearchParams({url:'https://www.doj.kr/ko/problems/897?category=doj/mathdoj/md1',lang:'ko'});
        assert.equal((await state.send('/fetch/doj/problem?'+problem,{headers})).status,202);
        assert.equal(queued.p_payload.url,'https://doj.kr/en/problems/897');
        assert.equal(queued.p_payload.native_id,897);
        assert.equal(queued.p_payload.lang,'ko');
        assert.equal((await post('/enqueue/fetch/doj/category',{url:'https://www.doj.kr/ko/categories/doj/mathdoj/md1'})).status,202);
        assert.equal(queued.p_payload.url,'https://doj.kr/en/categories/doj/mathdoj/md1');
        assert.equal(queued.p_payload.native_id,'doj/mathdoj/md1');
        assert.equal((await post('/enqueue/fetch/doj/contest',{url:'https://doj.kr.evil/en/contests/dc9'})).status,400);
        assert.equal((await post('/enqueue/fetch/doj/contest',{url:'https://doj.kr/ko/contests/dc9'})).status,202);
        assert.equal(queued.p_payload.url,contest);
        await state.env.ARCHIVES.put('round',JSON.stringify({ok:true,data:native}));
        assert.deepEqual((await (await post('/user/import',{source:'doj',jobId:J})).json()).data.saved.platforms,['doj']);
        delete headers.Authorization;
        headers['X-PS-Guest']='a'.repeat(64);
        assert.equal((await post('/user/import',{source:'doj',jobId:J})).status,404);
        assert.equal((await post('/enqueue/fetch/doj/contest',{url:contest})).status,202);
        assert.deepEqual((await (await post('/user/import',{source:'doj',jobId:J})).json()).data.saved.platforms,['doj']);
    } finally {state.restore();}
});

test('stored testing data needs a sign-in and is read with the user token',async()=>{
    const row={samples:{data:[{input:'1',output:'2'}],source:'collected'},type:{data:{kind:'batch'},source:'collected'}};
    const state=setup((name,input,options)=>{
        assert.equal(name,'problem_testing');
        assert.equal(options.headers.Authorization,'Bearer user-a');
        return {[input.p_problem_ids[0]]:row};
    });
    try {
        const post=(body,headers)=>state.send('/problem/testing',{method:'POST',headers:{'Content-Type':'application/json',...headers},body:JSON.stringify(body)});
        assert.equal((await post({problemIds:[P]})).status,401);
        const headers={Authorization:'Bearer user-a'};
        assert.deepEqual((await (await post({problemIds:[P]},headers)).json()).data,{[P]:row});
        for(const problemIds of [[],['x'],Array(101).fill(P),P]) assert.equal((await post({problemIds},headers)).status,400);
        assert.equal((await state.send('/problem/testing',{headers})).status,405);
    } finally {state.restore();}
});

// test_problem_testing.py checks that the crawler parses the same requests from the same links.
const pages=JSON.parse(await readFile(new URL('../fixtures/sample_pages.json',import.meta.url),'utf8'))
    .map(({links,requests})=>[links,...requests]);

function testingServer(links) {
    const world={saved:null,job:null,online:true,queued:0};
    world.state=setup((name,input)=>{
        if(name==='problem_testing') return world.saved?{[P]:world.saved}:{};
        if(name==='problem_judge_links') return links;
        if(name==='deployment_rate_limit') return true;
        if(name==='deployment_status') return {online:world.online};
        if(name==='deployment_enqueue') {
            world.queued++;
            if(!world.job || world.job.request.url!==input.p_payload.url) world.job={id:J,kind:input.p_kind,source:input.p_source,request:input.p_payload,status:'QUEUED',
                attempts:0,resultKey:null,createdAt:1700000000,updatedAt:1700000000};
            world.owner=input.p_owner;
            return world.job;
        }
        if(name==='deployment_job') return input.p_owner===world.owner?world.job:null;
        if(name==='save_problem_testing') {
            (world.saved||={})[input.p_part]={data:input.p_data,source:input.p_source,sourceUrl:input.p_source_url};
            return true;
        }
        throw new Error(name);
    });
    world.post=async(body,user='user-a')=>{
        const response=await world.state.send('/problem/testing/fetch',{method:'POST',
            headers:{'Content-Type':'application/json',Authorization:'Bearer '+user},body:JSON.stringify(body)});
        return [response.status,await response.json()];
    };
    world.finish=async(result,status='DONE')=>{
        Object.assign(world.job,{status,resultKey:'result'});
        await world.state.env.ARCHIVES.put('result',JSON.stringify(result));
    };
    return world;
}

test('missing samples are read from the problem\'s own judge page, stored and returned',async()=>{
    for(const [links,expected] of pages) {
        const world=testingServer(links);
        try {
            let [status,body]=await world.post({problemId:P});
            assert.equal(status,202);
            assert.equal(body.job.jobId,J);
            assert.deepEqual(world.job.request,expected);
            world.online=false;
            [status,body]=await world.post({problemId:P,jobId:J});
            assert.equal(status,202);
            assert.match(body.job.message,/offline/);
            assert.equal((await world.post({problemId:P,jobId:J},'user-b'))[0],404);
            const native={source:expected.source,url:expected.url,taskMode:'batch',
                limits:{timeMs:1500,memory:{value:1,unit:'GiB'}},samples:[
                {kind:'standard',input:'\n1\n',output:'2'},{kind:'grader',input:'3',output:null},{kind:'standard',input:null,output:'4'}]};
            await world.finish({ok:true,data:native});
            [status,body]=await world.post({problemId:P,jobId:J});
            assert.equal(status,200);
            const from={source:'judge',sourceUrl:expected.url};
            assert.deepEqual(body.data,{type:{data:{kind:'batch',timeMs:1500,memoryMb:1024},...from},
                samples:{data:[{input:'1\n',output:'2\n'},{input:'3\n',output:null}],...from}});
            assert.equal((await world.post({problemId:P}))[0],200);
            assert.equal(world.queued,1);
        } finally {world.state.restore();}
    }
});

test('each judge of a problem is tried until one has samples',async()=>{
    const [links,...requests]=pages.at(-1);
    assert.deepEqual(requests.map(page=>page.source),['qoj','ojuz','doj','cf']);
    const failures=[page=>({ok:true,data:{source:page.source,url:page.url,taskMode:null,limits:{timeMs:2000,memory:null},samples:null}}),
        ()=>({ok:false,error:{code:'UPSTREAM_BLOCKED',message:'Blocked.'}}),
        page=>({ok:true,data:{source:page.source,url:page.url,taskMode:null,limits:null,samples:[]}})];
    for(const works of [true,false]) {
        const world=testingServer(links);
        try {
            let [status,body]=await world.post({problemId:P});
            for(const [n,page] of requests.entries()) {
                assert.equal(status,202);
                assert.deepEqual(world.job.request,page);
                await world.finish(n<3?failures[n](page):works
                    ?{ok:true,data:{source:'cf',url:page.url,taskMode:'batch',limits:null,samples:[{kind:'standard',input:'1',output:'2'}]}}
                    :{ok:false,error:{code:'UPSTREAM_PARSE_ERROR',message:'Codeforces redirected.'}});
                [status,body]=await world.post({problemId:P,jobId:J});
            }
            assert.equal(world.queued,4);
            if(works) assert.equal(body.data.samples.data[0].output,'2\n');
            else {
                assert.deepEqual([status,body.error.code],[404,'SAMPLES_UNAVAILABLE']);
                assert.match(body.error.message,/PDF/);
                assert.equal(world.saved.type.data.timeMs,2000);
            }
        } finally {world.state.restore();}
    }
});

test('an interactive problem gives its type without samples',async()=>{
    const [links,request]=pages[0], world=testingServer(links);
    try {
        await world.post({problemId:P});
        await world.finish({ok:true,data:{source:'cf',url:request.url,taskMode:'interactive',limits:null,samples:[{kind:'standard',input:'1',output:'2'}]}});
        const [status,body]=await world.post({problemId:P,jobId:J});
        assert.equal(status,200);
        assert.deepEqual(body.data,{type:{data:{kind:'interactive'},source:'judge',sourceUrl:request.url}});
        assert.equal((await world.post({problemId:P}))[0],200);
        assert.equal(world.queued,1);
    } finally {world.state.restore();}
});

test('unusable judge pages store no samples',async()=>{
    const [{cf},request]=pages[0], links={cf};
    const native={source:'cf',url:request.url,taskMode:'batch',samples:[{kind:'standard',input:'1',output:'2'}]};
    for(const [result,code,status,job] of [
        [{ok:true,data:{...native,samples:null}},'SAMPLES_UNAVAILABLE',404],
        [{ok:true,data:{...native,url:'https://codeforces.com/contest/1/problem/A'}},'UPSTREAM_PARSE_ERROR',502],
        [{ok:false,error:{code:'UPSTREAM_BLOCKED',message:'Blocked.'}},'UPSTREAM_BLOCKED',502,'FAILED'],
    ]) {
        const world=testingServer(links);
        try {
            await world.post({problemId:P});
            await world.finish(result,job);
            const [found,body]=await world.post({problemId:P,jobId:J});
            assert.deepEqual([found,body.error.code],[status,code]);
            assert.equal(world.saved?.samples,undefined);
        } finally {world.state.restore();}
    }
    const world=testingServer(links);
    try {
        await world.post({problemId:P});
        world.job.request={...world.job.request,url:'https://codeforces.com/contest/1/problem/A'};
        await world.finish({ok:true,data:native});
        assert.equal((await world.post({problemId:P,jobId:J}))[0],400);
        assert.equal((await world.post({problemId:P,url:'https://codeforces.com/contest/1/problem/A'}))[0],400);
        assert.equal(world.saved,null);
    } finally {world.state.restore();}
    for(const none of [{boj:'https://acmicpc.net/problem/1000'},{qoj:'https://qoj.ac/contest/1/problem/2'},{ojuz:'https://oj.uz/problem/view/../x'},{cf:'http://127.0.0.1/contest/1/problem/A'}]) {
        const other=testingServer(none);
        try { assert.equal((await other.post({problemId:P}))[0],404); assert.equal(other.queued,0); }
        finally {other.state.restore();}
    }
});

test('ordinary accounts cannot enqueue administrative operations',async()=>{
    const state=setup(()=>{throw new Error('must not call RPC');});
    try {
        const response=await state.send('/admin/publish',{method:'POST',headers:{Authorization:'Bearer user-b','Content-Type':'application/json'},body:'{}'});
        assert.equal(response.status,403);
    } finally {state.restore();}
});

test('published tiers use a bounded read and deduplicate IDs',async()=>{
    const state=setup((name,input)=>{
        assert.equal(name,'problem_difficulty_batch');
        assert.deepEqual(input,{p_problem_ids:[P]});
        return {[P]:{level:0,fetchedAt:'2026-11-21T00:00:00Z'}};
    });
    const send=problemIds=>state.send('/problem/difficulties',{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({problemIds})
    });
    try {
        const response=await send([P,P]);
        assert.deepEqual(await response.json(),{ok:true,data:{[P]:{level:0,fetchedAt:'2026-11-21T00:00:00Z'}}});
        assert.equal((await send(Array(101).fill(P))).status,400);
        assert.equal((await send(['not-a-uuid'])).status,400);
        assert.equal(state.calls.length,1);
    } finally {state.restore();}
});

test('community votes accept all 30 tiers and keep earlier scores on their own scale',async()=>{
    const state=setup((name,input)=>{
        if(name==='deployment_rate_limit') return true;
        return {name,input};
    });
    const send=body=>state.send('/user/difficulty',{
        method:'POST',headers:{Authorization:'Bearer user-b','Content-Type':'application/json'},
        body:JSON.stringify({problemId:P,...body})
    });
    try {
        for (const tier of [1,30,null]) {
            const result=await (await send({tier})).json();
            assert.deepEqual(result.data,{name:'set_problem_tier_vote',input:{p_problem_id:P,p_tier:tier}});
        }
        assert.equal((await send({tier:31})).status,400);
        assert.equal((await send({tier:0})).status,400);
        assert.equal((await send({value:30})).status,400);
        assert.equal((await send({tier:15,value:5})).status,400);
    } finally {state.restore();}
});

test('BOJ and solved.ac submissions and results require an operator',async()=>{
    const queued=[];
    const state=setup((name,input)=>{
        if(name==='deployment_rate_limit')return true;
        if(name==='deployment_enqueue') {
            queued.push(input);
            return {id:J,status:'QUEUED',attempts:0,createdAt:1,updatedAt:1};
        }
        if(name==='deployment_job') {
            assert.equal(input.p_owner,`user:${A}`);
            return {id:J,source:'boj',kind:'fetch',status:'DONE',resultKey:'boj-result.json'};
        }
        throw new Error(name);
    });
    const headers={Authorization:'Bearer user-a'};
    const url='https://acmicpc.net/problem/10072';
    const path='/fetch/boj/problem?url='+encodeURIComponent(url)+'&sourceId=2629';
    try {
        assert.equal((await state.send(path)).status,401);
        assert.equal((await state.send(path,{headers:{Authorization:'Bearer user-b'}})).status,403);
        assert.equal((await state.send(path+'&sourceId=1254',{headers})).status,400);
        assert.equal((await state.send('/fetch/boj/problem?url=https://evil.example',{headers})).status,400);
        assert.equal((await state.send(path,{headers})).status,202);
        assert.deepEqual(queued[0].p_payload,{source:'boj',route:'/fetch/boj/problem',parameters:{url,sourceId:'2629'}});
        assert.equal(queued[0].p_owner,`user:${A}`);
        assert.equal(queued[0].p_kind,'fetch');
        const options={method:'POST',headers:{...headers,'Content-Type':'application/json'},
            body:JSON.stringify({url:'https://solved.ac/p/1000',sub:'a'})};
        assert.equal((await state.send('/enqueue/fetch/solvedac/difficulty',options)).status,202);
        assert.equal(queued[1].p_source,'solvedac');
        assert.deepEqual(queued[1].p_payload.parameters,{url:'https://solved.ac/p/1000',sub:'a'});
        await state.env.ARCHIVES.put('boj-result.json','{"ok":true}');
        const result='/job/result?id='+J;
        assert.equal((await state.send(result,{headers})).status,200);
        state.env.ADMIN_USER_IDS='';
        assert.equal((await state.send(result,{headers})).status,403);
    } finally {state.restore();}
});

test('a missing note object produces an error, not a blank editable note',async()=>{
    const state=setup(name=>{
        if(name==='problem_note')return {key:`notes/${A}/${P}/${V}.md`,version:V};
        throw new Error(name);
    });
    try {
        const response=await state.send('/user/note?problemId='+P,{headers:{Authorization:'Bearer user-a'}});
        assert.equal(response.status,503);
        assert.equal((await response.json()).error.code,'NOTE_UNAVAILABLE');
    } finally {state.restore();}
});

test('a note conflict removes only the rejected new object',async()=>{
    const state=setup(name=>{
        if(name==='deployment_rate_limit')return true;
        if(name==='save_problem_note')return Response.json({code:'PT409'},{status:409});
        throw new Error(name);
    });
    try {
        const previous=`notes/${A}/${P}/${V}.md`;
        await state.env.NOTES.put(previous,'previous text');
        const response=await state.send('/user/note?problemId='+P,{method:'POST',
            headers:{Authorization:'Bearer user-a','Content-Type':'application/json'},body:JSON.stringify({text:'new text',version:V})});
        assert.equal(response.status,409);
        assert.deepEqual([...state.env.NOTES.values.keys()],[previous]);
    } finally {state.restore();}
});

test('a lost note-save response retains bytes after a committed write',async()=>{
    let metadata;
    const state=setup((name,input)=>{
        if(name==='deployment_rate_limit')return true;
        if(name==='save_problem_note') {
            metadata={version:input.p_version,key:`notes/${A}/${P}/${input.p_version}.md`,updatedAt:'now'};
            throw new Error('connection lost after commit');
        }
        if(name==='problem_note')return metadata;
        throw new Error(name);
    });
    try {
        const response=await state.send('/user/note?problemId='+P,{method:'POST',
            headers:{Authorization:'Bearer user-a','Content-Type':'application/json'},body:JSON.stringify({text:'saved text',version:null})});
        assert.equal(response.status,200);
        assert.equal((await response.json()).data.version,metadata.version);
        assert.equal(await (await state.env.NOTES.get(metadata.key)).text(),'saved text');
    } finally {state.restore();}
});

test('solutions use the signed-in account and reject malformed requests before storage',async()=>{
    const state=setup((name,input)=>{
        if(name==='deployment_rate_limit')return true;
        if(name==='save_solution')return {id:V,version:1,created:true,input};
        if(name==='problem_solutions')return [];
        if(name==='solution')return null;
        if(name==='delete_solution')return true;
        throw new Error(name);
    });
    const files=[{name:'main.cpp',text:'int main(){}'}];
    const post=(path,body,token='user-a')=>state.send(path,{method:'POST',body:JSON.stringify(body),
        headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})}});
    try {
        const saved=await (await post('/user/solution',{problemId:P,files})).json();
        assert.deepEqual(saved.data.input,{p_problem_id:P,p_files:files,p_contest_id:null,p_practice_id:null});
        assert.equal(state.calls.at(-1).options.headers.Authorization,'Bearer user-a');
        assert.equal(state.calls.at(-1).options.headers.apikey,'sb_publishable_example');
        assert.equal((await post('/user/solution',{problemId:P,files},null)).status,401);
        for(const body of [{files},{problemId:'x',files},{problemId:P,files:'x'},{problemId:P,files:[null]},
            {problemId:P,files:[{name:'a.cpp',text:'\0'}]},{problemId:P,files,practiceId:1},{problemId:P,files,userId:B}]) {
            assert.equal((await post('/user/solution',body)).status,400);
        }
        const headers={Authorization:'Bearer user-a'};
        assert.deepEqual((await (await state.send('/user/solutions?problemId='+P,{headers})).json()).data,[]);
        assert.equal((await state.send('/user/solution?id='+V,{headers})).status,404);
        assert.equal((await state.send('/user/solution?id=x',{headers})).status,400);
        assert.equal((await post('/user/solution/delete',{id:V})).status,200);
        assert.equal((await state.send('/user/solution/delete',{headers})).status,405);
    } finally {state.restore();}
});

test('crawler completion acknowledgement can be retried without rewriting results',async()=>{
    const key=`jobs/${J}/${V}.json`;
    const state=setup(name=>{
        if(name==='deployment_job')return {id:J,lease:V,status:'DONE',resultKey:key};
        throw new Error(name);
    });
    try {
        const response=await state.send(`/agent/finish?id=${J}&lease=${V}`,{method:'POST',
            headers:{Authorization:'Bearer '+state.env.CRAWLER_TOKEN,'Content-Type':'application/json'},body:'{"ok":true}'});
        assert.equal(response.status,200);
        assert.equal(state.env.ARCHIVES.values.size,0);
    } finally {state.restore();}
});

test('archive downloads and HEAD use public metadata permissions',async()=>{
    const key='a'.repeat(64);
    const state=setup(name=>{
        if(name==='objects')return [{payload:{key,backend:'r2',contentType:'application/pdf'}}];
        throw new Error(name);
    });
    try {
        await state.env.ARCHIVES.put(key,'%PDF-1.7');
        const response=await state.send('/archive/'+P);
        assert.equal(response.status,200);
        assert.equal(await response.text(),'%PDF-1.7');
        assert.equal(state.calls[0].options.headers.apikey,'sb_publishable_example');
        assert.equal(state.calls[0].options.headers['Accept-Profile'],'archive');
        const head=await state.send('/archive/'+P,{method:'HEAD'});
        assert.equal(head.status,200);
        assert.equal(await head.text(),'');
        assert.equal(head.headers.get('Content-Length'),'8');
    } finally {state.restore();}
});

test('retired archive metadata cannot expose retained object bytes',async()=>{
    const state=setup(name=>{
        if(name==='objects')return [];
        throw new Error(name);
    });
    try {
        state.env.ARCHIVES.get=()=>{throw new Error('must not read retired bytes');};
        assert.equal((await state.send('/archive/'+P)).status,404);
    } finally {state.restore();}
});

test('a lost completion response retains the committed result for acknowledgement retry',async()=>{
    const key=`jobs/${J}/${V}.json`;
    let committed=false;
    const state=setup(name=>{
        if(name==='deployment_job')return {id:J,lease:V,status:committed?'DONE':'RUNNING',resultKey:committed?key:null};
        if(name==='deployment_finish') {committed=true;throw new Error('connection lost after commit');}
        throw new Error(name);
    });
    try {
        const options={method:'POST',headers:{Authorization:'Bearer '+state.env.CRAWLER_TOKEN,'Content-Type':'application/json'},body:'{"ok":true}'};
        assert.equal((await state.send(`/agent/finish?id=${J}&lease=${V}`,options)).status,503);
        assert.equal(await (await state.env.ARCHIVES.get(key)).text(),'{"ok":true}');
        assert.equal((await state.send(`/agent/finish?id=${J}&lease=${V}`,options)).status,200);
    } finally {state.restore();}
});

test('judge sync requires admin access and links only the authenticated admin',async()=>{
    const state=setup(name=>{
        if(name==='deployment_rate_limit') return true;
        if(name==='set_judge_sync_account') return V;
        if(name==='request_judge_sync') return new Response(null,{status:204});
        if(name==='add_judge_sync_account') return V;
        if(name==='request_judge_account_sync' || name==='unlink_judge_sync_account') return new Response(null,{status:204});
        if(name==='judge_sync_overview') return [{source:'doj',handle:'example',feeds:{}}];
        if(name==='judge_submission_history') return {submissions:[],nextCursor:null};
        throw new Error(name);
    });
    try {
        const headers={Authorization:'Bearer user-a','Content-Type':'application/json','X-PS-Checklist':'1'};
        const link=(source,auth=headers)=>state.send('/user/judge-sync',{method:'POST',headers:auth,body:JSON.stringify({source,handle:'example'})});
        const member={...headers,Authorization:'Bearer user-b'};
        assert.equal((await link('doj',member)).status,403);
        assert.equal((await state.send('/user/judge-sync',{headers:member})).status,403);
        const run=auth=>state.send('/user/judge-sync/run',{method:'POST',headers:auth,body:JSON.stringify({source:'doj'})});
        assert.equal((await run(member)).status,403);
        assert.equal((await link('qoj')).status,400);
        assert.equal((await link('ojuz',member)).status,403);
        assert.equal((await link('doj')).status,200);
        const mutation=state.calls.filter(call=>call.url.pathname.endsWith('/set_judge_sync_account'));
        assert.equal(mutation.length,1);
        assert.deepEqual(mutation[0].input,{p_user_id:A,p_source:'doj',p_handle:'example'});
        assert.equal(mutation[0].options.headers.apikey,state.env.SUPABASE_SERVICE_ROLE_KEY);
        assert.equal((await link('ojuz')).status,200);
        assert.deepEqual(state.calls.filter(call=>call.url.pathname.endsWith('/set_judge_sync_account')).at(-1).input,
            {p_user_id:A,p_source:'ojuz',p_handle:'example'});
        const queued=await run(headers);
        assert.equal(queued.status,200);
        assert.deepEqual(await queued.json(),{ok:true,data:[{source:'doj',handle:'example',feeds:{}}]});
        assert.deepEqual(state.calls.find(call=>call.url.pathname.endsWith('/request_judge_sync')).input,{p_user_id:A,p_source:'doj'});
        const accountAction=(action,body,auth=headers)=>state.send('/user/judge-sync/'+action,{
            method:'POST',headers:auth,body:JSON.stringify(body)
        });
        for(const [action,name,body,args] of [
            ['add','add_judge_sync_account',{source:'doj',handle:'second'},{p_source:'doj',p_handle:'second'}],
            ['run','request_judge_account_sync',{accountId:V},{p_account_id:V}],
            ['disconnect','unlink_judge_sync_account',{accountId:V},{p_account_id:V}],
        ]) {
            assert.equal((await accountAction(action,body,member)).status,403);
            assert.equal((await accountAction(action,body)).status,200);
            const [call]=state.calls.filter(entry=>entry.url.pathname.endsWith('/'+name));
            assert.deepEqual(call.input,{p_user_id:A,...args});
            assert.equal(call.options.headers.apikey,state.env.SUPABASE_SERVICE_ROLE_KEY);
        }
        assert.equal((await accountAction('add',{source:'doj',handle:null})).status,400);
        assert.equal((await accountAction('disconnect',{accountId:'bad'})).status,400);
        assert.equal((await accountAction('run',{accountId:V,source:'doj'})).status,400);
        assert.equal((await state.send('/user/submissions',{headers:member})).status,200);
        const history=await state.send('/user/submissions?problemId='+P,{headers});
        assert.equal(history.status,200);
        assert.equal(history.headers.get('Cache-Control'),'no-store');
        assert.deepEqual(await history.json(),{ok:true,data:{submissions:[],nextCursor:null}});
        assert.deepEqual(state.calls.at(-1).input,{p_problem_id:P});
        assert.equal((await state.send('/user/submissions')).status,401);
    } finally {state.restore();}
});
