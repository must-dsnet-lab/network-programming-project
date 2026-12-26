package org.rover.tianmen.preflight;

import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** Shared desktop hierarchy, sized for touch, with no server requirement for local play. */
final class TransportHome extends ScrollView {
    interface Actions {
        void drive(String route, String difficulty, String seat, boolean dual);
        void network(boolean account);
        void records();
        void exit();
    }

    static final String HELP = "左手转向\n沿左侧方向盘转动，手指一圈对应方向盘一圈，每侧最多两圈。按住保持角度，松手逐渐回正。所有视角的操作相同。"
            + "\n\n右手驾驶\n解除驻车，点按挡位与限速区提高前进限速，长按逐级降低。P 驻车、D 前进、R 倒车随车辆状态切换。按住油门或倒车，换向时先制动。倒车限速 4.5 km/h。"
            + "\n\n装卸与观察\n整车进站，停稳驻车后 A 卸货、B 装货。视角切换跟车和驾驶室。拖动环视，全图支持平移与双指缩放。镜正复位镜头，换车只切换观察目标。"
            + "\n\n行车菜单\n本机暂停整局，双窗共用计时。联机只制动本车，队友继续驾驶。失联按提示重连，仅本车保护锁定时需要复位。";
    private static final int INK=0xff102125, PANEL=0xff203538, GOLD=0xffffc560;
    private static final int WHITE=0xfff1f6f4, SOFT=0xffb4c8c7, TEAL=0xff86d8ca;
    private final LinearLayout body;
    private final Actions actions;
    private final SharedPreferences prefs;
    private final int[] selected = new int[3];
    private final String[][] labels={{"A 车 · 上山","B 车 · 下山"},{"短途","中途","长途"},{"简单","普通","困难"}};
    private final String[][] values={{"A","B"},{"short","medium","long"},{"easy","normal","hard"}};
    private final String[] starts={"上段补给站","山腰转运站","山脚总站"};
    private final int[] metres={775,1875,5900};
    private final Button[][] choices = new Button[3][];
    private String account = "未登录";
    private Button accountButton;
    private TextView summary;
    private boolean nested, dual;

    TransportHome(Context context, Actions actions) {
        super(context);
        this.actions=actions;
        prefs=context.getSharedPreferences("transport",Context.MODE_PRIVATE);
        setFillViewport(true);
        setBackgroundColor(INK);
        body = new LinearLayout(context);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setGravity(Gravity.CENTER_VERTICAL);
        addView(body, new ScrollView.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT));
        for(int i=0;i<3;i++) selected[i]=Math.max(0, Math.min(labels[i].length-1,prefs.getInt("selection"+i,i==2?1:0)));
        home();
    }

    @Override protected void onMeasure(int widthSpec, int heightSpec) {
        // Measure children with the final margins even on the first frame after launch or rotation.
        int w = MeasureSpec.getSize(widthSpec);
        int pad=Math.max(Math.min(dp(48),w/20),(w-dp(1030))/2);
        if (body.getPaddingLeft() != pad) body.setPadding(pad,dp(15),pad,dp(15));
        super.onMeasure(widthSpec, heightSpec);
    }

    private int dp(int n){ return Math.round(n*getResources().getDisplayMetrics().density); }
    private GradientDrawable box(int fill,int edge){
        GradientDrawable g=new GradientDrawable();
        g.setColor(fill); g.setCornerRadius(dp(7));
        if(edge!=0) g.setStroke(dp(1),edge);
        return g;
    }
    private TextView text(String title,int size,int color,boolean bold){
        TextView v=new TextView(getContext());
        v.setText(title);v.setTextColor(color);v.setTextSize(size);
        if(bold)v.setTypeface(Typeface.DEFAULT_BOLD);
        return v;
    }
    private Button button(String title,Runnable tap){
        Button b=new Button(getContext());
        b.setText(title);b.setAllCaps(false);b.setTextSize(15);b.setTextColor(WHITE);
        b.setMinWidth(0);b.setMinimumWidth(0);
        b.setPadding(dp(7),0,dp(7),0); b.setBackground(box(PANEL,0xff3d595a));
        b.setOnClickListener(v->tap.run());
        return b;
    }
    private LinearLayout row(){
        LinearLayout r=new LinearLayout(getContext());
        r.setGravity(Gravity.CENTER_VERTICAL);
        return r;
    }
    private void add(View child,int height,int gap){
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,height==-2?-2:dp(height));
        p.topMargin=dp(gap); body.addView(child,p);
    }
    private void cell(LinearLayout r,View child,float weight){
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,-1,weight);
        if(r.getChildCount()>0)p.leftMargin=dp(8);
        r.addView(child,p);
    }
    private void route(int type,String title,String info,boolean primary,Runnable tap){
        LinearLayout r=row();
        r.setPadding(dp(16),0,dp(15),0);
        r.setBackground(box(primary?0xff254247:PANEL,primary?0xff5d908b:0xff375152));
        r.setOnClickListener(v->tap.run());
        r.setFocusable(true);
        int color=primary?GOLD:WHITE;
        View badge=new View(getContext()){
            final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
            final Path path=new Path();
            @Override protected void onDraw(Canvas c){
                c.scale(getWidth()/30f,getHeight()/30f);
                paint.setStyle(Paint.Style.STROKE);paint.setStrokeWidth(1.9f);
                paint.setStrokeCap(Paint.Cap.ROUND);paint.setColor(color);
                if(type==0){
                    c.drawCircle(15,15,12,paint); c.drawCircle(15,15,3,paint);
                    c.drawLine(4,10,12,14,paint);c.drawLine(18,14,26,10,paint);c.drawLine(15,18,15,27,paint);
                }else if(type==1){
                    c.drawRoundRect(2,4,28,22,2,2,paint);c.drawLine(15,4,15,22,paint);
                    c.drawLine(10,26,20,26,paint);c.drawLine(15,22,15,26,paint);
                }else{
                    c.drawRect(11,2,19,9,paint);c.drawRect(2,20,10,27,paint);c.drawRect(20,20,28,27,paint);
                    path.reset();path.moveTo(6,20);path.lineTo(6,14);path.lineTo(24,14);path.lineTo(24,20);
                    c.drawPath(path,paint); c.drawLine(15,9,15,14,paint);
                }
            }
        };
        r.addView(badge,dp(26),dp(26));
        TextView name=text(title,19,color,true);
        name.setPadding(dp(13),0,dp(8),0);r.addView(name);
        TextView note=text(info,13,SOFT,false);
        note.setGravity(Gravity.CENTER_VERTICAL);
        cell(r,note,1);
        r.addView(text(" →",21,color,false));
        add(r,65,9);
    }
    void account(String user){
        account=user==null || user.isEmpty()?"未登录":user;
        if(accountButton!=null)accountButton.setText("联机账号   ·   "+account);
    }
    void home(){
        nested=false;
        body.removeAllViews();
        LinearLayout head=row();
        TextView title=text("天门山运输",26,WHITE,true);
        title.setGravity(Gravity.CENTER_VERTICAL);
        cell(head,title,1.06f);
        accountButton=button("",()->actions.network(true));
        account(account);
        accountButton.setMaxLines(1);
        accountButton.setEllipsize(android.text.TextUtils.TruncateAt.END);
        accountButton.setTextSize(13);
        head.addView(accountButton,Math.min(dp(200),getResources().getDisplayMetrics().widthPixels*43/100),dp(44));
        add(head,50,0);
        add(text("轻量版    /    TIANMEN HAULAGE",12,TEAL,true),-2,4);
        route(0,"单人运输","选择驾驶位，与 AI 队友协作",true,()->setup(false));
        route(1,"同机双人","同一设备，两扇驾驶窗",false,()->setup(true));
        route(2,"局域网联机","创建房间或加入队友",false,()->actions.network(false));
        LinearLayout lower=row();
        cell(lower,button("运输记录",actions::records),1);
        cell(lower,button("游戏设置",this::settings),1);
        cell(lower,button("退出游戏",actions::exit),1);
        add(lower,50,16);
        add(text("单人和同机双人可离线游玩，局域网联机需要登录。",12,SOFT,false),-2,14);
        scrollTo(0,0);
    }
    boolean back(){
        if(!nested)return false;
        home();
        return true;
    }
    private void header(String name){
        nested=true;
        body.removeAllViews();
        LinearLayout r=row();
        r.addView(button("←  返回主菜单",this::home),dp(128),dp(45));
        r.addView(text("    "+name,21,WHITE,true));
        add(r,48,0);scrollTo(0,0);
    }
    private void setup(boolean both){
        dual=both;
        header(both?"同机双人":"单人运输");
        String[] groups={both?"第一驾驶窗":"我的驾驶位","运输路线","难度"};
        for(int i=0;i<3;i++){
            add(text(groups[i],14,SOFT,false),-2,11);
            LinearLayout r=row();
            choices[i]=new Button[labels[i].length];
            for(int j=0;j<labels[i].length;j++){
                final int group=i, option=j;
                Button b=button(labels[i][j],()->{selected[group]=option;syncChoices();});
                choices[i][j]=b;
                cell(r,b,1);
            }
            add(r,48,5);
        }
        summary=text("",14,TEAL,false);
        add(summary,-2,13);
        syncChoices();
        Button launch=button(both?"开启双窗":"出发",()->{
            for(int i=0;i<3;i++)prefs.edit().putInt("selection"+i,selected[i]).apply();
            actions.drive(values[1][selected[1]],values[2][selected[2]],values[0][selected[0]],dual);
        });
        launch.setTextColor(INK);launch.setTypeface(Typeface.DEFAULT_BOLD);launch.setBackground(box(GOLD,0));
        add(launch,52,15);
    }
    private void syncChoices(){
        for(int i=0;i<choices.length;i++)for(int j=0;j<choices[i].length;j++){
            boolean on=selected[i]==j;
            Button b=choices[i][j];b.setSelected(on);
            b.setTextColor(on?GOLD:WHITE);
            b.setBackground(box(on?0xff493e2d:PANEL,on?GOLD:0xff405a5b));
        }
        String station=starts[selected[1]];
        String line=dual?station+"  ⇄  山顶工程站":selected[0]==0?station+"  →  山顶工程站 · 上山卸货":"山顶工程站  →  "+station+" · 下山装货";
        summary.setText(line+"     "+metres[selected[1]]+" 米");
    }
    int interval(){return prefs.getBoolean("economy",false)?50:30;}
    private void settings(){
        header("游戏设置");
        add(text("画面刷新",16,GOLD,true),-2,12);
        add(button(interval()==30?"流畅优先   ·   点击切换省电":"省电模式   ·   点击切换流畅",()->{
            prefs.edit().putBoolean("economy",interval()==30).apply();settings();
        }),48,7);
        add(text("操作说明",16,GOLD,true),-2,18);
        TextView guide=text(HELP,15,WHITE,false);
        guide.setLineSpacing(dp(4),1f);
        add(guide,-2,10);
    }
}
