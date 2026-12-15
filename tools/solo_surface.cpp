// Private off-screen WebView2 surface for the installed client's preview renderer.
// The parent supplies local resources and input frames through anonymous pipes.
#define NOMINMAX
#include <windows.h>
#include <shlwapi.h>
#include <WebView2.h>
#include <wrl.h>
#include <io.h>
#include <fcntl.h>
#include <cstdio>
#include <filesystem>
#include <string>
#include <vector>
using Microsoft::WRL::Callback;
using Microsoft::WRL::ComPtr;
ComPtr<ICoreWebView2Controller> controller;
ComPtr<ICoreWebView2> web;
ComPtr<ICoreWebView2Environment> runtime;
bool done=false,busy=false;
ULONGLONG alive=0;

void check(HRESULT hr) {
    if(FAILED(hr)) {fprintf(stderr,"WebView2 %08lx\n",hr); exit(2);}
}
void reply(const char *kind, const void *data,size_t n) {
    printf("%s %zu\n",kind,n);
    if(fwrite(data,1,n,stdout)!=n || fflush(stdout)) exit(3);
}
std::string utf8(PCWSTR w) {
    auto n=WideCharToMultiByte(CP_UTF8,0,w,-1,nullptr,0,nullptr,nullptr);
    std::string u(n,0);
    WideCharToMultiByte(CP_UTF8,0,w,-1,u.data(),n,nullptr,nullptr);
    u.resize(n-1);return u;
}
HRESULT resource(ICoreWebView2*, ICoreWebView2WebResourceRequestedEventArgs *event) {
    ComPtr<ICoreWebView2WebResourceRequest> request;
    check(event->get_Request(&request));
    LPWSTR url=nullptr;
    check(request->get_Uri(&url));
    std::string u=utf8(url); CoTaskMemFree(url);
    std::string root="https://solo.invalid";
    std::vector<unsigned char> bytes;
    std::wstring type=L"text/plain";
    if(u.find(root+"/")==0) {
        auto p=u.substr(root.size());
        reply("get",p.data(),p.size());
        char header[120];
        if(!fgets(header,sizeof(header),stdin)) exit(4);
        auto n=strtoul(header,nullptr,10);
        if(n>50000000) exit(5);
        bytes.resize(n);
        if(n && fread(bytes.data(),1,n,stdin)!=n) exit(6);
        if(p.find("/?")==0) type=L"text/html; charset=utf-8";
        if(p.find(".js")!=std::string::npos) type=L"text/javascript; charset=utf-8";
        if(p.find(".css")!=std::string::npos) type=L"text/css; charset=utf-8";
        if(p.find(".woff2")!=std::string::npos) type=L"font/woff2";
        if(p.find(".svg")!=std::string::npos) type=L"image/svg+xml";
        if(p.find(".png")!=std::string::npos) type=L"image/png";
        if(p.find(".jpg")!=std::string::npos) type=L"image/jpeg";
        if(p.find(".webp")!=std::string::npos) type=L"image/webp";
    }
    ComPtr<IStream> stream;
    stream.Attach(SHCreateMemStream(bytes.data(),(UINT)bytes.size()));
    auto headers=L"Cache-Control: no-store\r\nContent-Type: "+type;
    ComPtr<ICoreWebView2WebResourceResponse> result;
    check(runtime->CreateWebResourceResponse(stream.Get(),bytes.empty()?404:200,
        bytes.empty()?L"Not Found":L"OK",headers.c_str(),&result));
    return event->put_Response(result.Get());
}
HRESULT message(ICoreWebView2*,ICoreWebView2WebMessageReceivedEventArgs *event) {
    LPWSTR s=nullptr;
    if(FAILED(event->TryGetWebMessageAsString(&s))) return S_OK;
    std::string v=utf8(s);CoTaskMemFree(s);
    alive=GetTickCount64();
    if(v=="end"){done=true;return S_OK;}
    if(v!="frame"){reply("log",v.data(),v.size());return S_OK;}
    if(busy) return E_PENDING;
    busy=true;
    ComPtr<IStream> bytes;
    check(CreateStreamOnHGlobal(nullptr,TRUE,&bytes));
    return web->CapturePreview(COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_JPEG,bytes.Get(),
        Callback<ICoreWebView2CapturePreviewCompletedHandler>([bytes](HRESULT hr)->HRESULT{
            check(hr);
            STATSTG st{};check(bytes->Stat(&st,STATFLAG_NONAME));
            HGLOBAL h;check(GetHGlobalFromStream(bytes.Get(),&h));
            reply("jpg",GlobalLock(h),st.cbSize.LowPart);GlobalUnlock(h);
            busy=false;
            return web->PostWebMessageAsString(L"rendered");
        }).Get());
}
int wmain() {
    _setmode(_fileno(stdin),_O_BINARY);_setmode(_fileno(stdout),_O_BINARY);
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    check(CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED));
    int x=GetSystemMetrics(SM_XVIRTUALSCREEN)-2300;
    HWND w=CreateWindowExW(WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW,L"STATIC",L"",WS_POPUP,x,0,1920,1080,
        nullptr,nullptr,GetModuleHandle(nullptr),nullptr);
    RECT r{};
    if(!w || !GetWindowRect(w,&r)||MonitorFromRect(&r,MONITOR_DEFAULTTONULL)) return 7;
    ShowWindow(w,SW_SHOWNOACTIVATE);
    auto profile=std::filesystem::absolute(L".cache/solo/render-profile");
    check(CreateCoreWebView2EnvironmentWithOptions(nullptr,profile.c_str(),nullptr,
        Callback<ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler>(
        [w](HRESULT hr,ICoreWebView2Environment *env)->HRESULT{
            check(hr);runtime=env;
            return env->CreateCoreWebView2Controller(w,
                Callback<ICoreWebView2CreateCoreWebView2ControllerCompletedHandler>(
                [](HRESULT hr,ICoreWebView2Controller *c)->HRESULT{
                    check(hr);controller=c;
                    check(c->put_Bounds({0,0,1920,1080}));
                    check(c->put_IsVisible(TRUE));
                    check(c->get_CoreWebView2(&web));
                    ComPtr<ICoreWebView2_8> audio;
                    if(SUCCEEDED(web.As(&audio))) audio->put_IsMuted(TRUE);
                    EventRegistrationToken tok;
                    check(web->AddWebResourceRequestedFilter(L"*",COREWEBVIEW2_WEB_RESOURCE_CONTEXT_ALL));
                    check(web->add_WebResourceRequested(Callback<ICoreWebView2WebResourceRequestedEventHandler>(resource).Get(),&tok));
                    check(web->add_WebMessageReceived(Callback<ICoreWebView2WebMessageReceivedEventHandler>(message).Get(),&tok));
                    return web->Navigate(L"https://solo.invalid/?preview=1&stage=1");
                }).Get());
        }).Get()));
    alive=GetTickCount64();
    while(!done && GetTickCount64()-alive<20000) {
        MSG msg;
        while(PeekMessage(&msg,nullptr,0,0,PM_REMOVE)){ TranslateMessage(&msg);DispatchMessage(&msg); }
        Sleep(2);
    }
    if(controller)controller->Close();
    web.Reset();controller.Reset();runtime.Reset();DestroyWindow(w);
    return done?0:8;
}
