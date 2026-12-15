// Capture one verified Solo Arcanum window or test our own off-screen fixture.
// BGRA frames go to stdout at 24 fps. Diagnostics go to stderr.
#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <dxgi.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <winrt/Windows.Graphics.DirectX.h>
#include <cstdio>
#include <vector>
#include <io.h>
#include <fcntl.h>
#include <filesystem>
#include <stdexcept>
#include <algorithm>
#ifdef TEST_WEBVIEW
#include <WebView2.h>
#include <wrl.h>
using Microsoft::WRL::Callback;
using Microsoft::WRL::ComPtr;
ComPtr<ICoreWebView2Controller> controller;
ComPtr<ICoreWebView2> web;
void messages() {
    MSG msg;
    while(PeekMessage(&msg,nullptr,0,0,PM_REMOVE)) {
        TranslateMessage(&msg); DispatchMessage(&msg);
    }
}
void start_web(HWND w) {
    auto folder=std::filesystem::absolute(L".cache/solo/test-web-profile");
    HRESULT hr=CreateCoreWebView2EnvironmentWithOptions(nullptr,folder.c_str(),nullptr,
        Callback<ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler>(
        [w](HRESULT hr,ICoreWebView2Environment* env)->HRESULT {
            if(FAILED(hr)) return hr;
            return env->CreateCoreWebView2Controller(w,
                Callback<ICoreWebView2CreateCoreWebView2ControllerCompletedHandler>(
                [](HRESULT hr,ICoreWebView2Controller* c)->HRESULT {
                    if(FAILED(hr)) return hr;
                    controller=c;
                    c->put_Bounds({0,0,640,360});
                    c->put_IsVisible(TRUE);
                    c->get_CoreWebView2(&web);
                    return web->NavigateToString(LR"(<body style="margin:0"><script>
                    let i=0;setInterval(()=>document.body.style.background=
                    'rgb('+(42+i++%185)+',108,172)',40)</script>)");
                }).Get());
        }).Get());
    if(FAILED(hr)) throw std::runtime_error("WebView2 startup failed");
    auto start=GetTickCount64();
    while(!web && GetTickCount64()-start<12000) { messages(); Sleep(10); }
    if(!web) throw std::runtime_error("WebView2 startup timeout");
}
#endif

using namespace winrt;
using namespace winrt::Windows::Graphics::Capture;
namespace dx = winrt::Windows::Graphics::DirectX;

struct Target { DWORD pid; HWND window{}; int matches{}; };
BOOL CALLBACK find_window(HWND w, LPARAM p) {
    auto &t=*reinterpret_cast<Target*>(p);
    DWORD pid=0;
    GetWindowThreadProcessId(w,&pid);
    if(pid==t.pid && IsWindowVisible(w) && !GetWindow(w,GW_OWNER)
       && !(GetWindowLongPtr(w,GWL_EXSTYLE)&WS_EX_TOOLWINDOW)) {
        t.window=w;
        ++t.matches;
    }
    return TRUE;
}

HWND solo(DWORD pid) {
    wchar_t path[32768],local[32768];
    DWORD n=32768;
    handle proc{OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,FALSE,pid)};
    if(!proc || !QueryFullProcessImageNameW(proc.get(),0,path,&n) ||
       !GetEnvironmentVariableW(L"LOCALAPPDATA",local,32768) ||
       !std::filesystem::equivalent(path,std::filesystem::path(local)/L"Solo Arcanum"/L"desktop.exe"))
        throw std::runtime_error("not the installed Solo Arcanum process");
    Target t{pid};
    EnumWindows(find_window,reinterpret_cast<LPARAM>(&t));
    if(t.matches!=1 || IsIconic(t.window)) throw std::runtime_error("need one unminimized Solo window");
    return t.window;
}

bool isolated=false;
bool layered=false;
HWND fixture() {
    int x=isolated?10:GetSystemMetrics(SM_XVIRTUALSCREEN)-1000;
    HWND w=CreateWindowExW(WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW|(layered?WS_EX_LAYERED:0),L"STATIC",L"",
        WS_POPUP|SS_BLACKRECT,x,0,640,360,nullptr,nullptr,GetModuleHandle(nullptr),nullptr);
    if(!w) throw std::runtime_error("fixture failed");
    RECT r{};
    GetWindowRect(w,&r);
    if(!isolated && MonitorFromRect(&r,MONITOR_DEFAULTTONULL))
        throw std::runtime_error("fixture must be offscreen");
    ShowWindow(w,SW_SHOWNOACTIVATE);
    return w;
}

void paint(HWND w, int i) {
    auto win=GetDC(w);
    auto dc=layered?CreateCompatibleDC(win):win;
    HBITMAP map=layered?CreateCompatibleBitmap(win,640,360):nullptr;
    auto old=layered?SelectObject(dc,map):nullptr;
    RECT r{0,0,640,360};
    HBRUSH b=CreateSolidBrush(i<0?RGB(255,0,0):RGB(42+i%185,108,172));
    FillRect(dc,&r,b);
    DeleteObject(b);
    r.left=(i*7)%600; r.right=r.left+40; r.bottom=60;
    FillRect(dc,&r,(HBRUSH)GetStockObject(WHITE_BRUSH));
    if(layered) {
        SIZE size{640,360};
        POINT src{};
        if(!UpdateLayeredWindow(w,nullptr,nullptr,&size,dc,&src,0,nullptr,ULW_OPAQUE))
            throw std::runtime_error("layer update failed");
        SelectObject(dc,old); DeleteObject(map); DeleteDC(dc);
    }
    ReleaseDC(w,win);
    GdiFlush();
}

int wmain(int argc,wchar_t** argv) try {
    isolated=argc==2 && !wcscmp(argv[1],L"--isolated-test");
    layered=argc==2 && !wcscmp(argv[1],L"--surface-test");
    bool videoTest=argc==2 && !wcscmp(argv[1],L"--test-video");
    bool test=isolated || layered || videoTest || (argc==2 && !wcscmp(argv[1],L"--test"));
    if(isolated) {
        auto name=L"CricketWindowTest"+std::to_wstring(GetCurrentProcessId());
        HDESK desktop=CreateDesktopW(name.c_str(),nullptr,nullptr,0,GENERIC_ALL,nullptr);
        if(!desktop || !SetThreadDesktop(desktop))
            throw std::runtime_error("cannot create private test desktop");
    }
    if(!test && argc!=3) throw std::runtime_error("use --test or PID seconds");
    int seconds=test?8:_wtoi(argv[2]);
    if(seconds<1 || seconds>3600) throw std::runtime_error("invalid duration");
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
#ifdef TEST_WEBVIEW
    if(!test || isolated || layered) throw std::runtime_error("use --test");
    init_apartment(apartment_type::single_threaded);
#else
    init_apartment(apartment_type::multi_threaded);
#endif
    if(!GraphicsCaptureSession::IsSupported()) throw std::runtime_error("window capture unsupported");
    DWORD pid=test?GetCurrentProcessId():_wtoi(argv[1]);
    HWND w=test?fixture():solo(pid);
#ifdef TEST_WEBVIEW
    start_web(w);
#endif
#ifndef TEST_WEBVIEW
    if(test) paint(w,0);
#endif
    auto interop=get_activation_factory<GraphicsCaptureItem,IGraphicsCaptureItemInterop>();
    GraphicsCaptureItem item{nullptr};
    check_hresult(interop->CreateForWindow(w,guid_of<GraphicsCaptureItem>(),put_abi(item)));
    DWORD owner=0;
    GetWindowThreadProcessId(w,&owner);
    if(owner!=pid) throw std::runtime_error("window changed");
    com_ptr<ID3D11Device> gpu;
    com_ptr<ID3D11DeviceContext> ctx;
    check_hresult(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT,
        nullptr,0,D3D11_SDK_VERSION,gpu.put(),nullptr,ctx.put()));
    winrt::Windows::Foundation::IInspectable wrapper{nullptr};
    check_hresult(CreateDirect3D11DeviceFromDXGIDevice(gpu.as<IDXGIDevice>().get(),
        reinterpret_cast<::IInspectable**>(put_abi(wrapper))));
    auto size=item.Size();
    auto pool=Direct3D11CaptureFramePool::CreateFreeThreaded(
        wrapper.as<dx::Direct3D11::IDirect3DDevice>(),dx::DirectXPixelFormat::B8G8R8A8UIntNormalized,2,size);
    auto session=pool.CreateCaptureSession(item);
    session.IsCursorCaptureEnabled(false);
    com_ptr<ID3D11Texture2D> staging;
    session.StartCapture();
    int width=size.Width,height=size.Height;
    std::vector<unsigned char> buf(size_t(width)*height*4);
    _setmode(_fileno(stdout),_O_BINARY);
    fprintf(stderr,"BGRA %d %d 24\n",width,height); fflush(stderr);
    HWND cover=nullptr;
    int count[4]{}, changes[4]{}, valid[4]{}, written=0, previous=-1;
    auto start=GetTickCount64();
    int received=0;
    bool ready=false;
    for(int i=0;i<seconds*24;++i) {
        auto due=start+i*1000ULL/24;
        auto now=GetTickCount64();
        if(due>now) Sleep(DWORD(due-now));
        if(!IsWindow(w) || (!test && IsIconic(w))) break;
        if(test) {
            if(i==48) {
                cover=fixture(); paint(cover,-1);
                SetWindowPos(cover,HWND_TOP,0,0,0,0,SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE);
            }
            if(i==96) ShowWindow(w,SW_SHOWMINNOACTIVE);
            if(i==144) ShowWindow(w,SW_SHOWNOACTIVATE);
            RECT rect{},other{};
            GetWindowRect(w,&rect);
            if(!!IsIconic(w)!=(i>=96 && i<144))
                throw std::runtime_error("unexpected minimize state");
            if(!isolated && !IsIconic(w) && MonitorFromRect(&rect,MONITOR_DEFAULTTONULL))
                throw std::runtime_error("unexpected monitor overlap");
            if(i>=48 && i<96) {
                GetWindowRect(cover,&other);
                if(!EqualRect(&rect,&other) || GetWindow(w,GW_HWNDPREV)!=cover)
                    throw std::runtime_error("occlusion unverified");
            }
#ifndef TEST_WEBVIEW
            paint(w,i);
#endif
            MSG msg;
            while(PeekMessage(&msg,nullptr,0,0,PM_REMOVE)) {
                TranslateMessage(&msg); DispatchMessage(&msg);
            }
        }
        auto f=pool.TryGetNextFrame();
        if(f) {
            auto dim=f.ContentSize();
            if(dim.Width!=width || dim.Height!=height) {
                if(!test) break;
                continue;
            }
            auto access=f.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
            com_ptr<ID3D11Texture2D> tex;
            check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D),tex.put_void()));
            if(!staging) {
                D3D11_TEXTURE2D_DESC desc{};
                tex->GetDesc(&desc);
                desc.Usage=D3D11_USAGE_STAGING; desc.BindFlags=0;
                desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ; desc.MiscFlags=0;
                check_hresult(gpu->CreateTexture2D(&desc,nullptr,staging.put()));
            }
            ctx->CopyResource(staging.get(),tex.get());
            D3D11_MAPPED_SUBRESOURCE m{};
            check_hresult(ctx->Map(staging.get(),0,D3D11_MAP_READ,0,&m));
            for(int y=0;y<height;++y)
                memcpy(buf.data()+size_t(y)*width*4,(BYTE*)m.pData+size_t(y)*m.RowPitch,width*4);
            ctx->Unmap(staging.get(),0);
            if(!ready && !test) { start=GetTickCount64(); i=0; }
            ready=true;
            ++received;
            if(test) {
                int k=i/48;
                ++count[k];
                auto b=buf.data()+(height/2*width+width/2)*4;
                if(abs(int(b[0])-172)<4 && abs(int(b[1])-108)<4) {
                    ++valid[k];
                    if(previous!=b[2]) ++changes[k];
                    previous=b[2];
                }
            }
        }
        if(ready && (!test || videoTest)) {
            if(fwrite(buf.data(),1,buf.size(),stdout)!=buf.size()) break;
            ++written;
        }
    }
    session.Close(); pool.Close();
    if(test) {
#ifdef TEST_WEBVIEW
        controller->Close();
        web.Reset(); controller.Reset();
#endif
        if(cover) DestroyWindow(cover);
        DestroyWindow(w);
        const char* names[]={isolated?"private":"offscreen","covered","minimized","restored"};
        for(int j=0;j<4;++j)
            fprintf(stderr,"%s frames=%d marker=%d changes=%d\n",names[j],count[j],valid[j],changes[j]);
        return changes[0]>5 && changes[1]>5 && changes[3]>5?0:2;
    }
    fprintf(stderr,"written=%d received=%d\n",written,received);
    return written==seconds*24 && received>1?0:3;
} catch(hresult_error const& e) {
    fprintf(stderr,"WGC error %08x %s\n",unsigned(e.code().value),to_string(e.message()).c_str());
    return 1;
} catch(std::exception const& e) {
    fprintf(stderr,"%s\n",e.what()); return 1;
}
