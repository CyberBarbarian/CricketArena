// Private off-screen WebView2 surface for the installed client's preview renderer.
// The parent supplies local resources and input frames through anonymous pipes.
// Default mode captures JPEG via CapturePreview; --wgc captures native BGRA via
// Direct3D11 Windows Graphics Capture for smooth 30/60fps recordings.
#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <dxgi.h>
#include <shlwapi.h>
#include <WebView2.h>
#include <wrl.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <winrt/Windows.Graphics.DirectX.h>
#include <io.h>
#include <fcntl.h>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <string>
#include <vector>
using Microsoft::WRL::Callback;
using Microsoft::WRL::ComPtr;
namespace wg = winrt::Windows::Graphics;
namespace wgc = winrt::Windows::Graphics::Capture;
namespace dx = winrt::Windows::Graphics::DirectX;

ComPtr<ICoreWebView2Controller> controller;
ComPtr<ICoreWebView2> web;
ComPtr<ICoreWebView2Environment> runtime;
bool done=false,busy=false,use_wgc=false,wgc_ready=false;
ULONGLONG alive=0;

winrt::com_ptr<ID3D11Device> wgc_gpu;
winrt::com_ptr<ID3D11DeviceContext> wgc_ctx;
winrt::com_ptr<ID3D11Texture2D> wgc_staging;
wgc::GraphicsCaptureItem wgc_item{nullptr};
wgc::Direct3D11CaptureFramePool wgc_pool{nullptr};
wgc::GraphicsCaptureSession wgc_session{nullptr};
int wgc_w=1920, wgc_h=1080;
std::vector<unsigned char> wgc_buf;

void check(HRESULT hr) {
    if(FAILED(hr)) {fprintf(stderr,"WebView2 %08lx\n",hr); exit(2);}
}
void reply(const char *kind, const void *data,size_t n) {
    printf("%s %zu\n",kind,n);
    if(n && fwrite(data,1,n,stdout)!=n) exit(3);
    if(fflush(stdout)) exit(3);
}
void start_wgc(HWND w) {
    if(!wgc::GraphicsCaptureSession::IsSupported()) {
        fprintf(stderr,"WGC unsupported\n"); exit(9);
    }
    auto interop=winrt::get_activation_factory<wgc::GraphicsCaptureItem,IGraphicsCaptureItemInterop>();
    winrt::check_hresult(interop->CreateForWindow(w,winrt::guid_of<wgc::GraphicsCaptureItem>(),winrt::put_abi(wgc_item)));
    winrt::check_hresult(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT,
        nullptr,0,D3D11_SDK_VERSION,wgc_gpu.put(),nullptr,wgc_ctx.put()));
    winrt::Windows::Foundation::IInspectable wrapper{nullptr};
    winrt::check_hresult(CreateDirect3D11DeviceFromDXGIDevice(wgc_gpu.as<IDXGIDevice>().get(),
        reinterpret_cast<::IInspectable**>(winrt::put_abi(wrapper))));
    auto size=wgc_item.Size();
    wgc_w=size.Width; wgc_h=size.Height;
    wgc_buf.assign(size_t(wgc_w)*wgc_h*4, 0);
    wgc_pool=wgc::Direct3D11CaptureFramePool::CreateFreeThreaded(
        wrapper.as<dx::Direct3D11::IDirect3DDevice>(),dx::DirectXPixelFormat::B8G8R8A8UIntNormalized,2,size);
    wgc_session=wgc_pool.CreateCaptureSession(wgc_item);
    wgc_session.IsCursorCaptureEnabled(false);
    wgc_session.StartCapture();
}
bool grab_wgc_latest() {
    wgc::Direct3D11CaptureFrame latest{nullptr};
    while(auto next=wgc_pool.TryGetNextFrame()) {
        latest=next;
    }
    if(!latest) return false;
    auto access=latest.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
    winrt::com_ptr<ID3D11Texture2D> tex;
    winrt::check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D),tex.put_void()));
    D3D11_TEXTURE2D_DESC desc{};
    tex->GetDesc(&desc);
    if(!wgc_staging || int(desc.Width)!=wgc_w || int(desc.Height)!=wgc_h) {
        wgc_w=int(desc.Width); wgc_h=int(desc.Height);
        wgc_buf.resize(size_t(wgc_w)*wgc_h*4);
        desc.Usage=D3D11_USAGE_STAGING; desc.BindFlags=0;
        desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ; desc.MiscFlags=0;
        wgc_staging=nullptr;
        winrt::check_hresult(wgc_gpu->CreateTexture2D(&desc,nullptr,wgc_staging.put()));
    }
    wgc_ctx->CopyResource(wgc_staging.get(),tex.get());
    D3D11_MAPPED_SUBRESOURCE m{};
    winrt::check_hresult(wgc_ctx->Map(wgc_staging.get(),0,D3D11_MAP_READ,0,&m));
    for(int y=0;y<wgc_h;++y)
        memcpy(wgc_buf.data()+size_t(y)*wgc_w*4,(BYTE*)m.pData+size_t(y)*m.RowPitch,size_t(wgc_w)*4);
    wgc_ctx->Unmap(wgc_staging.get(),0);
    if(!wgc_ready) {
        bool non_black=false;
        for(size_t i=0;i+2<wgc_buf.size();i+=256) {
            if(wgc_buf[i] || wgc_buf[i+1] || wgc_buf[i+2]) { non_black=true; break; }
        }
        if(!non_black) return false;
    }
    wgc_ready=true;
    return true;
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
    if(use_wgc) {
        bool fresh=grab_wgc_latest();
        auto wait_start=GetTickCount64();
        while(!wgc_ready && GetTickCount64()-wait_start<5000) {
            MSG msg;
            while(PeekMessage(&msg,nullptr,0,0,PM_REMOVE)){ TranslateMessage(&msg);DispatchMessage(&msg); }
            Sleep(5);
            fresh=grab_wgc_latest();
        }
        if(!wgc_ready) { fprintf(stderr,"WGC no initial frame\n"); exit(10); }
        if(fresh) reply("bgra",wgc_buf.data(),wgc_buf.size());
        else reply("same","",0);
        return web->PostWebMessageAsString(L"rendered");
    }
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
int wmain(int argc,wchar_t** argv) {
    use_wgc=(argc>=2 && !wcscmp(argv[1],L"--wgc"));
    _setmode(_fileno(stdin),_O_BINARY);_setmode(_fileno(stdout),_O_BINARY);
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if(use_wgc) winrt::init_apartment(winrt::apartment_type::single_threaded);
    else check(CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED));
    int x=GetSystemMetrics(SM_XVIRTUALSCREEN)-2300;
    HWND w=CreateWindowExW(WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW,L"STATIC",L"",WS_POPUP,x,0,1920,1080,
        nullptr,nullptr,GetModuleHandle(nullptr),nullptr);
    RECT r{};
    if(!w || !GetWindowRect(w,&r)||MonitorFromRect(&r,MONITOR_DEFAULTTONULL)) return 7;
    ShowWindow(w,SW_SHOWNOACTIVATE);
    if(use_wgc) start_wgc(w);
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
        Sleep(1);
    }
    if(wgc_session) wgc_session.Close();
    if(wgc_pool) wgc_pool.Close();
    wgc_session=nullptr; wgc_pool=nullptr; wgc_item=nullptr;
    wgc_staging=nullptr; wgc_ctx=nullptr; wgc_gpu=nullptr;
    if(controller)controller->Close();
    web.Reset();controller.Reset();runtime.Reset();DestroyWindow(w);
    return done?0:8;
}
