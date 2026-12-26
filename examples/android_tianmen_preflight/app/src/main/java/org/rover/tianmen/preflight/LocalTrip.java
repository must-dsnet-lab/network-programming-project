package org.rover.tianmen.preflight;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.res.Configuration;
import android.graphics.Color;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;
import java.util.concurrent.Executor;

/** One clock, one outstanding frame and one result, regardless of the number of touch surfaces. */
final class LocalTrip extends FrameLayout implements DrivePane.Listener {
    interface Bridge { JSONObject call(String operation, Object... args); }
    private final Activity activity;
    private final Executor worker;
    private final Bridge bridge;
    private final Runnable onExit;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final LinearLayout panes;
    private final DrivePane[] windows;
    private final String[] seats;
    private final SeatCommand[] intent = {SeatCommand.BRAKE, SeatCommand.BRAKE};
    private final int interval;
    private final String title;
    private final TextView loading;
    private boolean closing, ready, paused, completed, background;
    private int generation;
    private AlertDialog dialog;
    private final Runnable tick = this::readFrame;

    LocalTrip(Activity a, Executor worker, Bridge bridge, Runnable onExit, TransportHome menu,
              String route, String difficulty, String seat, boolean dual) {
        super(a);
        activity=a;
        this.worker=worker;
        this.bridge=bridge;
        this.onExit=onExit;
        interval=menu.interval();
        seats=dual?new String[]{seat,"A".equals(seat)?"B":"A"}:new String[]{seat};
        title=(dual?"同机双人":"单人运输   ·   "+seat+" 车")+"   ·   "+
                ("easy".equals(difficulty)?"简单":"hard".equals(difficulty)?"困难":"普通")+"难度";
        setBackgroundColor(0xff102125);
        setMotionEventSplittingEnabled(true);
        panes=new LinearLayout(a);
        panes.setMotionEventSplittingEnabled(true);
        panes.setBackgroundColor(0xff537472);
        addView(panes,new LayoutParams(-1,-1));
        windows=new DrivePane[seats.length];
        for(int i=0;i<windows.length;i++){
            windows[i]=new DrivePane(a,seats[i],dual,this);
            windows[i].setDrivingEnabled(false);
            panes.addView(windows[i]);
        }
        layoutPanes(getResources().getConfiguration());
        loading=new TextView(a);
        loading.setText(title+"\n正在载入山路…");
        loading.setTextSize(19);
        loading.setGravity(Gravity.CENTER);
        loading.setBackgroundColor(0xff102125);
        loading.setTextColor(Color.WHITE);
        addView(loading,new LayoutParams(-1,-1));
        a.getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        worker.execute(()->{
            JSONObject result=bridge.call("start",route,difficulty,seat,dual);
            JSONObject road=result.optBoolean("ok")?bridge.call("map_data"):null;
            ui.post(()->{
                if(closing)return;
                if(road==null || !road.has("points")){
                    fail(result.optString("message","无法载入道路，请重试。"));
                    return;
                }
                for(DrivePane pane:windows)pane.setRoad(road);
                ready=true;
                loading.setVisibility(GONE);
                if(background)freeze(); else resume();
            });
        });
    }

    private void layoutPanes(Configuration cfg){
        boolean side=cfg.orientation==Configuration.ORIENTATION_LANDSCAPE;
        panes.setOrientation(side?LinearLayout.HORIZONTAL:LinearLayout.VERTICAL);
        for(int i=0;i<windows.length;i++){
            LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(side?0:-1,side?-1:0,1f);
            if(i==1){
                int gap=Math.round(2*getResources().getDisplayMetrics().density);
                if(side)p.leftMargin=gap;else p.topMargin=gap;
            }
            windows[i].setLayoutParams(p);
        }
    }
    @Override protected void onConfigurationChanged(Configuration cfg){
        super.onConfigurationChanged(cfg);
        layoutPanes(cfg);
    }

    @Override public void onInput(String seat,float throttle,float brake,float steering,
                                  boolean reverse,int limit,String gear){
        intent[seat.equals(seats[0])?0:1]=new SeatCommand(throttle,brake,steering,reverse,limit,gear);
    }
    @Override public void onAction(String seat,String action){
        if(!ready||paused||closing||completed)return;
        worker.execute(()->bridge.call("action",seat,action));
    }
    private void readFrame(){
        if(paused||closing||!ready||completed)return;
        int id=generation;
        long due=SystemClock.uptimeMillis()+interval;
        SeatCommand[] pair=intent.clone();
        worker.execute(()->{
            for(int i=0;i<seats.length;i++){
                SeatCommand c=pair[i];
                bridge.call("input",seats[i],c.throttle,c.brake,c.steering,c.reverse,c.limit,c.gear);
            }
            JSONObject state=bridge.call("state");
            ui.post(()->{
                if(id!=generation||closing||paused)return;
                JSONObject view=state.optJSONObject("view");
                JSONObject world=view==null?null:view.optJSONObject("state");
                if(world==null){
                    fail(state.optString("message","运输状态读取失败。"));
                    return;
                }
                for(DrivePane pane:windows)pane.setState(state);
                String note=state.optString("feedback","");
                if(!note.isEmpty())Toast.makeText(activity,note,Toast.LENGTH_SHORT).show();
                JSONObject outcome=world.optJSONObject("result");
                if(outcome!=null){
                    completed=true;
                    enable(false);
                    String status=state.optBoolean("history_saved")?"已保存到本机记录。":"本机记录保存失败，请检查存储空间。";
                    dialog=TripRecords.result(activity,outcome,title,status,this::leave,this::restart);
                }else ui.postAtTime(tick,due);
            });
        });
    }

    private void enable(boolean on){
        for(DrivePane pane:windows)pane.setDrivingEnabled(on);
    }
    private void freeze(){
        if(closing||completed||paused)return;
        paused=true;
        generation++;
        ui.removeCallbacks(tick);
        enable(false);
        worker.execute(()->bridge.call("pause",true));
    }
    private void resume(){
        if(closing||completed||!ready)return;
        if(background){freeze();return;}
        paused=false;
        generation++;
        ui.removeCallbacks(tick);
        worker.execute(()->bridge.call("pause",false));
        enable(true);
        ui.post(tick);
    }
    private void restart(){
        if(closing)return;
        freeze();
        completed=false;
        ready=false;
        int id=++generation;
        worker.execute(()->{
            JSONObject restart=bridge.call("restart");
            ui.post(()->{
                if(id!=generation||closing)return;
                if(!restart.optBoolean("ok")){fail(restart.optString("message"));return;}
                ready=true;
                for(DrivePane pane:windows)pane.resetTrip();
                resume();
            });
        });
    }
    private void confirm(boolean retry){
        String action=retry?"重新开始":"结束本局";
        dialog=new AlertDialog.Builder(activity).setTitle(action+"？")
            .setMessage("当前未完成的运输进度将丢失。")
            .setPositiveButton(retry?"确认重开":"确认结束",(d,b)->{if(retry)restart();else leave();})
            .setNegativeButton("返回",(d,b)->openMenu()).setOnCancelListener(d->openMenu()).show();
    }
    @Override public void onMenu(String seat){
        if(closing||!ready||paused||completed)return;
        freeze();
        openMenu();
    }
    private void openMenu(){
        if(closing||!ready||completed||background)return;
        dialog=new AlertDialog.Builder(activity).setTitle(title+"   /   已暂停")
            .setItems(new String[]{"继续驾驶","重新开始","操作说明","结束本局"},(d,item)->{
                if(item==0)resume();
                if(item==1 || item==3)confirm(item==1);
                if(item==2)dialog=new AlertDialog.Builder(activity).setTitle("操作说明")
                    .setMessage(TransportHome.HELP).setPositiveButton("返回菜单",(v,w)->openMenu())
                    .setOnCancelListener(v->openMenu()).show();
            }).setOnCancelListener(d->resume()).show();
    }
    void background(boolean hidden){
        background=hidden;
        if(!ready||completed||closing)return;
        if(hidden)freeze();
        else if(paused&&(dialog==null||!dialog.isShowing()))openMenu();
    }
    void back(){
        if(!ready)leave();
        else onMenu(seats[0]);
    }
    private void fail(String text){
        Toast.makeText(activity,text,Toast.LENGTH_LONG).show();
        leave();
    }
    void close(){
        closing=true;
        generation++;
        ui.removeCallbacks(tick);
        if(dialog!=null)dialog.dismiss();
        enable(false);
        activity.getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        worker.execute(()->bridge.call("leave"));
    }
    private void leave(){
        if(closing)return;
        close();
        onExit.run();
    }
}
